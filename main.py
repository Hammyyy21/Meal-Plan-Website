"""MealMate AI (Meal Plan Tracker) backend - FastAPI + PostgreSQL. Sprint 4 modules are in api_sprint4.py."""
import os, uuid
from datetime import date, datetime, timedelta

import bcrypt
import psycopg2
import psycopg2.errors
import psycopg2.extras
from fastapi import Cookie, Depends, FastAPI, HTTPException, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field

DB_DSN = os.getenv("DATABASE_URL", "dbname=mealplan user=postgres password=postgres host=localhost")
SESSION_HOURS = 8
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "0") == "1"   # set COOKIE_SECURE=1 on Render (HTTPS)
app = FastAPI(title="Meal Plan Tracker API")


def db():
    conn = psycopg2.connect(DB_DSN, cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        yield conn
    finally:
        conn.close()


class RegisterIn(BaseModel):
    first_name: str = Field(min_length=1, max_length=50)
    last_name: str = Field(default="", max_length=50)
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


def current_user(session_id: str | None = Cookie(default=None), conn=Depends(db)):
    """Basic session handling: look up a non-revoked, non-expired session cookie."""
    if not session_id:
        raise HTTPException(401, "Not logged in")
    with conn.cursor() as cur:
        cur.execute(
            """SELECT u.user_id, u.first_name, u.last_name, u.email, r.role_name
               FROM user_sessions s JOIN users u ON u.user_id = s.user_id
               JOIN roles r ON r.role_id = u.role_id
               WHERE s.session_id = %s AND NOT s.revoked AND s.expires_at > NOW()
                 AND u.account_status = 'active'""", (session_id,))
        user = cur.fetchone()
    if not user:
        raise HTTPException(401, "Session expired")
    return user


def admin_only(user=Depends(current_user)):
    if user["role_name"] != "admin":
        raise HTTPException(403, "Admin access required")
    return user


@app.post("/api/register", status_code=201)
def register(body: RegisterIn, conn=Depends(db)):
    if len(body.password.encode()) > 72:      # bcrypt limit is 72 BYTES, not characters
        raise HTTPException(422, "Password must be 72 bytes or fewer")
    pw = bcrypt.hashpw(body.password.encode(), bcrypt.gensalt()).decode()
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM users WHERE email = %s", (body.email.lower(),))
        if cur.fetchone():
            raise HTTPException(409, "Email already registered")
        try:
            cur.execute(
                """INSERT INTO users (role_id, first_name, last_name, email, password_hash)
                   VALUES ((SELECT role_id FROM roles WHERE role_name='user'), %s,%s,%s,%s)
                   RETURNING user_id""",
                (body.first_name, body.last_name, body.email.lower(), pw))
        except psycopg2.errors.UniqueViolation:
            conn.rollback()
            raise HTTPException(409, "Email already registered")
        uid = cur.fetchone()["user_id"]
    conn.commit()
    return {"user_id": uid, "message": "Account created"}


@app.post("/api/login")
def login(body: LoginIn, response: Response, conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute("SELECT user_id, password_hash, account_status FROM users WHERE email=%s",
                    (body.email.lower(),))
        u = cur.fetchone()
        if not u or not bcrypt.checkpw(body.password.encode(), u["password_hash"].encode()):
            raise HTTPException(401, "Invalid email or password")
        if u["account_status"] != "active":
            raise HTTPException(403, "Account is not active")
        sid = str(uuid.uuid4())
        cur.execute("INSERT INTO user_sessions (session_id, user_id, expires_at) "
                    "VALUES (%s,%s, NOW() + make_interval(hours => %s))",
                    (sid, u["user_id"], SESSION_HOURS))
        cur.execute("UPDATE users SET last_login_at = NOW() WHERE user_id=%s", (u["user_id"],))
    conn.commit()
    response.set_cookie("session_id", sid, httponly=True, samesite="lax", secure=COOKIE_SECURE,
                        max_age=SESSION_HOURS * 3600)
    return {"message": "Logged in"}


@app.post("/api/logout")
def logout(response: Response, session_id: str | None = Cookie(default=None), conn=Depends(db)):
    if session_id:
        with conn.cursor() as cur:
            cur.execute("UPDATE user_sessions SET revoked = TRUE WHERE session_id = %s", (session_id,))
        conn.commit()
    response.delete_cookie("session_id")
    return {"message": "Logged out"}


@app.get("/api/me")
def me(user=Depends(current_user)):
    return user


@app.get("/api/admin/users")
def list_users(q: str | None = None, status: str | None = None, role: str | None = None,
               _=Depends(admin_only), conn=Depends(db)):
    """UC-10: list users; optional ?q=<email text>, ?status=active|suspended|deleted, ?role=user|admin."""
    conds, params = [], []
    if q and q.strip():
        esc = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conds.append("u.email ILIKE %s"); params.append("%" + esc + "%")
    if status:
        if status not in ("active", "suspended", "deleted"):
            raise HTTPException(400, "status must be active, suspended or deleted")
        conds.append("u.account_status = %s"); params.append(status)
    if role:
        if role not in ("user", "admin"):
            raise HTTPException(400, "role must be user or admin")
        conds.append("r.role_name = %s"); params.append(role)
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    with conn.cursor() as cur:
        cur.execute(f"""SELECT u.user_id, u.email, r.role_name, u.account_status, u.created_at
                        FROM users u JOIN roles r ON r.role_id=u.role_id {where}
                        ORDER BY u.user_id""", params)
        return cur.fetchall()


@app.patch("/api/admin/users/{user_id}/status")
def set_status(user_id: int, status: str, admin=Depends(admin_only), conn=Depends(db)):
    if status not in ("active", "suspended"):
        raise HTTPException(400, "status must be 'active' or 'suspended'")
    if user_id == admin["user_id"]:
        raise HTTPException(400, "Admins cannot change their own account status")
    with conn.cursor() as cur:
        cur.execute("UPDATE users SET account_status=%s WHERE user_id=%s RETURNING user_id", (status, user_id))
        if not cur.fetchone():
            raise HTTPException(404, "User not found")
    conn.commit()
    return {"user_id": user_id, "account_status": status}


@app.patch("/api/admin/users/{user_id}/role")
def set_role(user_id: int, role: str, admin=Depends(admin_only), conn=Depends(db)):
    if role not in ("user", "admin"):
        raise HTTPException(400, "role must be 'user' or 'admin'")
    if user_id == admin["user_id"]:
        raise HTTPException(400, "Admins cannot change their own role")
    with conn.cursor() as cur:
        cur.execute("""UPDATE users SET role_id=(SELECT role_id FROM roles WHERE role_name=%s)
                       WHERE user_id=%s RETURNING user_id""", (role, user_id))
        if not cur.fetchone():
            raise HTTPException(404, "User not found")
    conn.commit()
    return {"user_id": user_id, "role_name": role}


# SPRINT3_BUDGET_GOALS_API
from datetime import date
from decimal import Decimal

class BudgetIn(BaseModel):
    period_start: date
    period_end: date
    limit_amount: Decimal = Field(gt=0)
    spent_amount: Decimal = Field(default=0, ge=0)

class GoalIn(BaseModel):
    goal_type: str
    target_value: Decimal = Field(gt=0)
    current_value: Decimal = Field(default=0, ge=0)
    start_value: Decimal | None = Field(default=None, gt=0)
    unit: str = Field(min_length=1, max_length=20)
    label: str | None = Field(default=None, max_length=80)
    target_date: date | None = None

@app.get('/api/budgets')
def get_budgets(user=Depends(current_user), conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute('SELECT budget_id, period_start, period_end, limit_amount, spent_amount FROM budgets WHERE user_id=%s ORDER BY period_start DESC', (user['user_id'],))
        return cur.fetchall()

@app.post('/api/budgets', status_code=201)
def add_budget(body: BudgetIn, user=Depends(current_user), conn=Depends(db)):
    if body.period_end < body.period_start:
        raise HTTPException(400, 'End date must be on or after start date')
    with conn.cursor() as cur:
        cur.execute('INSERT INTO budgets (user_id, period_start, period_end, limit_amount, spent_amount) VALUES (%s,%s,%s,%s,%s) RETURNING budget_id', (user['user_id'],body.period_start,body.period_end,body.limit_amount,body.spent_amount))
        result=cur.fetchone()
    conn.commit()
    return result

@app.delete('/api/budgets/{budget_id}')
def delete_budget(budget_id:int, user=Depends(current_user), conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute('DELETE FROM budgets WHERE budget_id=%s AND user_id=%s RETURNING budget_id',(budget_id,user['user_id']))
        deleted=cur.fetchone()
    if not deleted: raise HTTPException(404,'Budget not found')
    conn.commit()
    return {'message':'Deleted'}

@app.get('/api/goals')
def get_goals(user=Depends(current_user), conn=Depends(db)):
    import mealplan_logic as L
    with conn.cursor() as cur:
        cur.execute('SELECT goal_id, goal_type, target_value, current_value, start_value, label, unit, start_date, target_date, status FROM goals WHERE user_id=%s ORDER BY goal_id DESC', (user['user_id'],))
        rows = cur.fetchall()
    for g in rows:
        g['progress'] = L.goal_progress(g['goal_type'], g['start_value'], g['current_value'], g['target_value'])
    return rows

@app.post('/api/goals', status_code=201)
def add_goal(body: GoalIn, user=Depends(current_user), conn=Depends(db)):
    import mealplan_logic as L
    start = body.start_value
    if body.goal_type in ('weight_loss', 'weight_gain', 'maintain') and start is None:
        start = body.current_value if body.current_value > 0 else None
    err = L.validate_goal(body.goal_type, start, body.target_value, body.current_value)
    if err: raise HTTPException(400, err)
    if body.goal_type == 'custom' and not (body.label or '').strip():
        raise HTTPException(400, 'Give your custom goal a name')
    if body.target_date and body.target_date < date.today():
        raise HTTPException(400, 'Target date cannot be in the past')
    unit = L.GOAL_UNITS.get(body.goal_type, body.unit)
    current = body.current_value if body.current_value > 0 else (start or 0)
    with conn.cursor() as cur:
        cur.execute('INSERT INTO goals (user_id,goal_type,target_value,current_value,start_value,label,unit,target_date) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING goal_id',(user['user_id'],body.goal_type,body.target_value,current,start,(body.label or '').strip() or None,unit,body.target_date))
        result=cur.fetchone()
    conn.commit()
    return result

@app.patch('/api/goals/{goal_id}')
def update_goal(goal_id:int, current_value:Decimal=0, user=Depends(current_user), conn=Depends(db)):
    if current_value<0: raise HTTPException(400,'Progress cannot be negative')
    with conn.cursor() as cur:
        cur.execute('UPDATE goals SET current_value=%s WHERE goal_id=%s AND user_id=%s RETURNING goal_id',(current_value,goal_id,user['user_id']))
        updated=cur.fetchone()
    if not updated: raise HTTPException(404,'Goal not found')
    conn.commit()
    return updated

@app.delete('/api/goals/{goal_id}')
def delete_goal(goal_id:int, user=Depends(current_user), conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute('DELETE FROM goals WHERE goal_id=%s AND user_id=%s RETURNING goal_id',(goal_id,user['user_id']))
        deleted=cur.fetchone()
    if not deleted: raise HTTPException(404,'Goal not found')
    conn.commit()
    return {'message':'Deleted'}


# SPRINT3 GROCERY LIST API
class GroceryItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    quantity: float = Field(gt=0, le=100000)
    unit: str = Field(min_length=1, max_length=30)
    estimated_price: float = Field(ge=0, le=1000000)

class GroceryCheckedIn(BaseModel):
    purchased: bool

@app.get("/api/grocery-items")
def grocery_list(user=Depends(current_user), conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute("SELECT item_id, name, quantity::float AS quantity, unit, estimated_price::float AS estimated_price, purchased FROM grocery_list_items WHERE user_id=%s ORDER BY item_id DESC", (user["user_id"],))
        return cur.fetchall()

@app.post("/api/grocery-items", status_code=201)
def grocery_add(body: GroceryItemIn, user=Depends(current_user), conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO grocery_list_items (user_id,name,quantity,unit,estimated_price) VALUES (%s,%s,%s,%s,%s) RETURNING item_id", (user["user_id"], body.name.strip(), body.quantity, body.unit.strip(), body.estimated_price))
        item_id = cur.fetchone()["item_id"]
    conn.commit()
    return {"item_id":item_id}

@app.patch("/api/grocery-items/{item_id}")
def grocery_check(item_id: int, body: GroceryCheckedIn, user=Depends(current_user), conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute("UPDATE grocery_list_items SET purchased=%s WHERE item_id=%s AND user_id=%s RETURNING item_id", (body.purchased, item_id, user["user_id"]))
        if not cur.fetchone():
            raise HTTPException(404, "Item not found")
    conn.commit()
    return {"ok":True}

@app.delete("/api/grocery-items/{item_id}")
def grocery_delete(item_id: int, user=Depends(current_user), conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute("DELETE FROM grocery_list_items WHERE item_id=%s AND user_id=%s RETURNING item_id", (item_id, user["user_id"]))
        if not cur.fetchone():
            raise HTTPException(404, "Item not found")
    conn.commit()
    return {"ok":True}
# END SPRINT3 GROCERY LIST API


# SPRINT3_AI_CHATBOT_API
import json
import urllib.request
import urllib.error

class ChatPromptIn(BaseModel):
    message: str = Field(min_length=1, max_length=1500)
    chat_session_id: int | None = None

@app.get('/api/chat/sessions')
def chat_sessions(user=Depends(current_user), conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute("""SELECT s.chat_session_id, s.started_at,
                (SELECT message_text FROM chat_messages m WHERE m.chat_session_id=s.chat_session_id ORDER BY message_id ASC LIMIT 1) AS preview
                FROM chat_sessions s WHERE s.user_id=%s ORDER BY s.started_at DESC LIMIT 30""", (user['user_id'],))
        return cur.fetchall()

@app.get('/api/chat/sessions/{chat_session_id}/messages')
def chat_history(chat_session_id:int, user=Depends(current_user), conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute('SELECT 1 FROM chat_sessions WHERE chat_session_id=%s AND user_id=%s', (chat_session_id,user['user_id']))
        if not cur.fetchone(): raise HTTPException(404,'Chat not found')
        cur.execute('SELECT sender,message_text,sent_at FROM chat_messages WHERE chat_session_id=%s ORDER BY message_id ASC LIMIT 100', (chat_session_id,))
        return cur.fetchall()

@app.post('/api/chat/message')
def chat_message(body:ChatPromptIn, user=Depends(current_user), conn=Depends(db)):
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise HTTPException(503, "AI chatbot is not configured yet. Add GEMINI_API_KEY in Render Environment.")
    message=body.message.strip()
    if not message: raise HTTPException(400,'Enter a message')
    with conn.cursor() as cur:
        if body.chat_session_id is not None:
            cur.execute('SELECT 1 FROM chat_sessions WHERE chat_session_id=%s AND user_id=%s', (body.chat_session_id,user['user_id']))
            if not cur.fetchone(): raise HTTPException(404,'Chat not found')
            session_id=body.chat_session_id
        else:
            cur.execute('INSERT INTO chat_sessions(user_id) VALUES (%s) RETURNING chat_session_id',(user['user_id'],))
            session_id=cur.fetchone()['chat_session_id']
        cur.execute('SELECT sender,message_text FROM chat_messages WHERE chat_session_id=%s ORDER BY message_id DESC LIMIT 12',(session_id,))
        history=list(reversed(cur.fetchall()))
    messages=[{'role':'system','content': 'You are MealPlan Assistant, a friendly practical meal-planning helper. Help with recipes, grocery lists, budget-conscious meals and general nutrition. Be clear and concise. Do not claim access to the user’s actual pantry, budget, or health records. Do not diagnose medical conditions or prescribe diets. Ask about allergies before recommending risky ingredients. Never claim nutritional estimates are exact.'}]
    for item in history:
        messages.append({'role':'assistant' if item['sender']=='bot' else 'user','content':item['message_text']})
    messages.append({'role':'user','content':message})
    payload = json.dumps({
        "model": "gemini-3.5-flash-lite",        "messages": messages,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        data=payload,
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req,timeout=60) as response:
            result=json.load(response)
        reply=result['choices'][0]['message']['content'].strip()
        if not reply: raise ValueError('Empty AI response')
    except (urllib.error.HTTPError,urllib.error.URLError,TimeoutError,ValueError,KeyError,IndexError) as exc:
        # Do not return API error bodies, which may expose provider/account details.
        print(f"Gemini request failed: {type(exc).__name__}, HTTP status={getattr(exc, 'code', None)}", flush=True)
        raise HTTPException(502, 'AI service unavailable. Check API key, billing, and Render logs, then retry.') from exc
    with conn.cursor() as cur:
        cur.execute('INSERT INTO chat_messages(chat_session_id,sender,message_text) VALUES (%s,%s,%s)',(session_id,'user',message))
        cur.execute('INSERT INTO chat_messages(chat_session_id,sender,message_text) VALUES (%s,%s,%s)',(session_id,'bot',reply))
    conn.commit()
    return {'chat_session_id':session_id,'reply':reply}
# END SPRINT3_AI_CHATBOT_API


# SPRINT3_RECOMMENDATIONS_API
from typing import Literal

# Curated, approximate examples. Allergens are explicit and exclusions are conservative.
MEAL_CATALOG = [
    {"id":1,"name":"Chicken & Brown Rice Bowl","description":"Grilled chicken, brown rice, broccoli and olive oil.","tags":["high-protein","gluten-free"],"allergens":[],"ingredients":["chicken","brown rice","broccoli","olive oil"],"minutes":30,"cost":4.50,"protein":42,"calories":520},
    {"id":2,"name":"Black Bean Burrito Bowl","description":"Rice, black beans, peppers, salsa and avocado.","tags":["vegan","vegetarian","gluten-free"],"allergens":[],"ingredients":["rice","black beans","bell peppers","salsa","avocado"],"minutes":20,"cost":3.20,"protein":17,"calories":480},
    {"id":3,"name":"Salmon & Sweet Potato","description":"Baked salmon, roasted sweet potato and spinach.","tags":["high-protein","gluten-free"],"allergens":["fish"],"ingredients":["salmon","sweet potato","spinach"],"minutes":35,"cost":7.50,"protein":36,"calories":540},
    {"id":4,"name":"Lentil Vegetable Soup","description":"Lentils, carrots, celery and tomatoes simmered together.","tags":["vegan","vegetarian","gluten-free"],"allergens":[],"ingredients":["lentils","carrots","celery","tomatoes"],"minutes":40,"cost":2.80,"protein":19,"calories":350},
    {"id":5,"name":"Turkey Lettuce Wraps","description":"Seasoned ground turkey in crisp lettuce with vegetables.","tags":["high-protein","gluten-free"],"allergens":[],"ingredients":["ground turkey","lettuce","carrots","cucumber"],"minutes":25,"cost":4.80,"protein":34,"calories":390},
    {"id":6,"name":"Greek Yogurt Berry Bowl","description":"Greek yogurt, berries and oats.","tags":["vegetarian","high-protein"],"allergens":["dairy"],"ingredients":["greek yogurt","berries","oats"],"minutes":5,"cost":2.90,"protein":24,"calories":320},
    {"id":7,"name":"Chickpea Spinach Curry","description":"Chickpeas, spinach and tomatoes with curry spices, served over rice.","tags":["vegan","vegetarian","gluten-free"],"allergens":[],"ingredients":["chickpeas","spinach","tomatoes","rice"],"minutes":30,"cost":3.60,"protein":16,"calories":450},
    {"id":8,"name":"Egg & Potato Breakfast Skillet","description":"Eggs, potatoes, bell peppers and onions.","tags":["vegetarian","gluten-free"],"allergens":["eggs"],"ingredients":["eggs","potatoes","bell peppers","onions"],"minutes":20,"cost":2.70,"protein":21,"calories":430},
]

class RecommendationSettingsIn(BaseModel):
    diet: Literal['any','vegetarian','vegan','high-protein','gluten-free'] = 'any'
    allergies: list[Literal['peanuts','tree-nuts','dairy','eggs','fish','shellfish','soy','wheat','sesame']] = Field(default_factory=list)
    max_cost: float = Field(default=8, gt=0, le=1000)

@app.get('/api/recommendations/settings')
def recommendation_settings(user=Depends(current_user), conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute('SELECT diet,allergies,max_cost FROM recommendation_settings WHERE user_id=%s',(user['user_id'],))
        item=cur.fetchone()
    if not item: return {'diet':'any','allergies':[],'max_cost':8.0}
    return {'diet':item['diet'],'allergies':item['allergies'],'max_cost':float(item['max_cost'])}

@app.put('/api/recommendations/settings')
def save_recommendation_settings(body:RecommendationSettingsIn,user=Depends(current_user),conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO recommendation_settings(user_id,diet,allergies,max_cost) VALUES (%s,%s,%s,%s)
            ON CONFLICT(user_id) DO UPDATE SET diet=EXCLUDED.diet,allergies=EXCLUDED.allergies,max_cost=EXCLUDED.max_cost""",
            (user['user_id'],body.diet,list(set(body.allergies)),body.max_cost))
    conn.commit()
    return {'ok':True}

@app.get('/api/recommendations/catalog')
def recommended_meals_catalog(user=Depends(current_user),conn=Depends(db)):
    settings=recommendation_settings(user,conn)
    diet=settings['diet']; allergies=set(settings['allergies']); budget=settings['max_cost']
    # Explicit allergy labels; curated meals only. Not a guarantee against cross-contact.
    meals=[m for m in MEAL_CATALOG if (diet=='any' or diet in m['tags'])
           and not (allergies & set(m['allergens'])) and m['cost']<=budget]
    meals=sorted(meals,key=lambda m:(0 if diet!='any' and diet in m['tags'] else 1,m['cost']))
    return {'meals':meals,'count':len(meals),'settings':settings,'note':'Costs and nutrition are estimates per serving. Check ingredient labels and cross-contact risks for allergies.'}
# END SPRINT3_RECOMMENDATIONS_API

# SPRINT3_INVENTORY_API  (uses tables: ingredients, inventory_items)
class InventoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    category: str = Field(default="other", pattern="^(produce|protein|dairy|grains|other)$")
    quantity: Decimal = Field(gt=0, le=100000)
    unit: str = Field(min_length=1, max_length=20)
    expiration_date: date | None = None

@app.get("/api/inventory")
def inventory_list(user=Depends(current_user), conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute("""SELECT i.item_id, g.name, g.category, i.quantity::float AS quantity, i.unit,
                              i.expiration_date
                       FROM inventory_items i JOIN ingredients g ON g.ingredient_id = i.ingredient_id
                       WHERE i.user_id=%s ORDER BY i.expiration_date NULLS LAST, g.name""", (user["user_id"],))
        return cur.fetchall()

@app.post("/api/inventory", status_code=201)
def inventory_add(body: InventoryIn, user=Depends(current_user), conn=Depends(db)):
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "Item name is required")
    with conn.cursor() as cur:
        cur.execute("SELECT ingredient_id FROM ingredients WHERE lower(name)=lower(%s)", (name,))
        row = cur.fetchone()
        if row:
            ingredient_id = row["ingredient_id"]
            # the food already exists (maybe saved earlier with another category): keep the category the user just picked
            cur.execute("UPDATE ingredients SET category=%s WHERE ingredient_id=%s", (body.category, ingredient_id))
        else:
            cur.execute("""INSERT INTO ingredients (name, default_unit, category) VALUES (%s,%s,%s)
                           ON CONFLICT (name) DO UPDATE SET category = EXCLUDED.category
                           RETURNING ingredient_id""", (name, body.unit.strip(), body.category))
            ingredient_id = cur.fetchone()["ingredient_id"]
        # same food added twice -> quantities add up instead of erroring on the UNIQUE(user, ingredient) rule
        cur.execute("""INSERT INTO inventory_items (user_id, ingredient_id, quantity, unit, expiration_date)
                       VALUES (%s,%s,%s,%s,%s)
                       ON CONFLICT (user_id, ingredient_id) DO UPDATE
                       SET quantity = inventory_items.quantity + EXCLUDED.quantity,
                           unit = EXCLUDED.unit,
                           expiration_date = COALESCE(EXCLUDED.expiration_date, inventory_items.expiration_date),
                           updated_at = NOW()
                       RETURNING item_id""",
                    (user["user_id"], ingredient_id, body.quantity, body.unit.strip(), body.expiration_date))
        item_id = cur.fetchone()["item_id"]
    conn.commit()
    return {"item_id": item_id}

@app.delete("/api/inventory/{item_id}")
def inventory_delete(item_id: int, user=Depends(current_user), conn=Depends(db)):
    with conn.cursor() as cur:
        cur.execute("DELETE FROM inventory_items WHERE item_id=%s AND user_id=%s RETURNING item_id", (item_id, user["user_id"]))
        if not cur.fetchone():
            raise HTTPException(404, "Item not found")
    conn.commit()
    return {"ok": True}
# END SPRINT3_INVENTORY_API

# SPRINT4_API  (recipes, calendar, preferences, summary, water, notifications, grocery orders)
# Lives in api_sprint4.py; it reuses current_user/db from this file, so login/session rules are unchanged.
from api_sprint4 import build_router
app.include_router(build_router(current_user, db))
# END SPRINT4_API

app.mount("/", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "frontend"), html=True))
