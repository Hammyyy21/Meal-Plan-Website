# MealMate AI – Meal Plan Tracker

A full-stack web application that brings meal planning, recipe discovery, pantry tracking, budgeting, goal tracking and nutrition reporting into one place. Built for the **Software Engineering** course at Georgia State University (Fall 2026, Group 5).

## Final Project Video Demonstration

[**▶ Watch the Meal Plan Tracker – Final Project Demonstration (Google Drive)**](https://drive.google.com/file/d/1KhgnkcYQcYee_1qakz39XYNybDe60EO5/view?usp=sharing)

## Overview

People juggle food-related tasks across calendars, recipe sites, spreadsheets and shopping apps, which leads to forgotten ingredients, unbalanced nutrition, food waste and overspending. MealMate AI combines these tasks in a single platform and adds an AI chatbot and personalized recommendations to help users meet their nutrition and budget goals.

## Features

| Module | Description |
|---|---|
| **Login / Logout** | Registration, login, logout, session handling, and separate user/admin roles |
| **Chatbot** | AI assistant for meal, recipe and nutrition questions |
| **Interactive Calendar** | Week/month planner for breakfast, lunch, dinner and snacks with drag and drop |
| **Recipe Database** | Searchable recipes with ingredients, instructions, nutrition, and favorites |
| **Dietary Preferences** | Diet types, allergies and dislikes used to filter recipes |
| **Inventory Tracker** | Pantry items with quantities, units and expiration alerts |
| **Portion Scaling** | Ingredient and nutrition values scale to the chosen servings |
| **Grocery List & Delivery** | List built from planned meals minus pantry stock, with delivery order support |
| **Goal Tracking** | Weight, calorie, protein and custom goals with progress monitoring |
| **Budget Planning** | Weekly/monthly budgets compared with grocery spending |
| **Recommendations** | Recipe suggestions based on preferences, goals, pantry and budget |
| **Nutrition Dashboard** | Calorie, macro and water tracking against goals |
| **Admin** | List users, suspend/reactivate accounts, change roles |

## Tech Stack

- **Backend:** Python, FastAPI, Pydantic, Uvicorn
- **Database:** PostgreSQL (hosted on Neon), accessed with `psycopg2`
- **Frontend:** HTML, CSS, JavaScript
- **Security:** bcrypt password hashing, UUID sessions in HttpOnly cookies, parameterized SQL
- **AI:** OpenAI API (chatbot)
- **Hosting:** Render (backend), Neon (database)
- **Tooling:** Git, GitHub Projects

> Early sprints used Django. The project now uses FastAPI, so the old Django requirements file and `django_backend` code are no longer used.

## Architecture

A page in the browser calls a FastAPI route. The route validates input, applies business rules, reads or writes PostgreSQL, and returns JSON that the page renders. Only theme and layout preferences (dark mode, etc.) are kept in `localStorage`.

```
Browser (HTML/CSS/JS)  --HTTPS-->  FastAPI on Render  --psycopg2-->  PostgreSQL on Neon
```

## Project Structure

```
Meal-Plan-Website/
├── main.py                # FastAPI app: auth, sessions, admin, budgets, goals, grocery list, chatbot, pantry
├── api_sprint4.py         # Sprint 4 routes (recipes, calendar, nutrition, recommendations, etc.)
├── mealplan_logic.py      # Business rules as plain, testable functions
├── tests/                 # 29 unit tests for the business rules
├── schema_v3.sql          # Builds the 22 Sprint 3 tables (rerunnable)
├── schema_v4.sql          # Adds 3 tables, new columns, and starter data (rerunnable)
├── seed_demo.py           # Creates admin/demo accounts and sample data
├── verify_demo.py         # End-to-end API check (~80 behaviors)
├── schema.sql / setup_db.py   # Legacy scripts that DROP tables (throw-away local DB only)
├── *.html / *.js / *.css  # Frontend pages and scripts (calendar, recipes, inventory, grocery, ...)
└── README.md
```

## Getting Started

### Prerequisites

- Python 3.10+ and pip
- A PostgreSQL database (a free Neon project works)
- Git

### Installation

```bash
git clone https://github.com/Hammyyy21/Meal-Plan-Website.git
cd Meal-Plan-Website

# Create and activate a virtual environment
python -m venv venv
venv\Scripts\activate          # Windows
source venv/bin/activate       # macOS/Linux

pip install -r requirements.txt
```

### Configuration

Set these environment variables (never commit them to GitHub):

| Variable | Required | Purpose |
|---|---|---|
| `DATABASE_URL` | Yes | PostgreSQL connection string (Neon) |
| `OPENAI_API_KEY` | For chatbot | Enables the AI chatbot |
| `DELIVERY_API_URL` | Optional | Delivery service endpoint. If unset, orders are simulated and return a `SIM-` confirmation |

### Set up the database

Run the scripts in your SQL editor (e.g., the Neon SQL editor), in order:

1. `schema_v3.sql`
2. `schema_v4.sql`

Both use `IF NOT EXISTS` / `ON CONFLICT`, so they are safe to rerun and never drop anything. Version 4 loads 47 ingredients, 13 recipes and 65 recipe-ingredient lines.

> Avoid `schema.sql` and `setup_db.py` on a real database: they drop tables.

### (Optional) Load demo data

```bash
python seed_demo.py --sample-data
```

This creates admin and demo accounts and fills the demo user's pantry, budget, goal, grocery list, preferences, a week of meals, favorites and water logs.

### Run the app

```bash
uvicorn main:app --reload
```

The app is then available at `http://127.0.0.1:8000/`.

## Testing

```bash
# 29 business-rule unit tests (no database needed)
python -m unittest discover -s tests

# End-to-end check against a running site (login, recipes, scaling, calendar,
# pantry, preferences, goals, recommendations, grocery, budget, admin)
python verify_demo.py <site url>
```

The chatbot check passes once `OPENAI_API_KEY` is set on the server.

## API Summary

| Area | Routes |
|---|---|
| Accounts | `POST /api/register`, `/api/login`, `/api/logout`; `GET /api/me` |
| Preferences | `GET/PUT /api/preferences`; `POST /api/password` |
| Recipes | `GET /api/recipes`; `GET /api/recipes/{id}?servings=`; `PUT/DELETE /api/recipes/{id}/favorite` |
| Calendar | `GET/POST /api/calendar`; `PATCH/DELETE /api/calendar/{id}` |
| Dashboard | `GET /api/summary`; `GET/PUT /api/water` |
| Pantry & alerts | `/api/inventory`, `/api/notifications` |
| Grocery | `/api/grocery/*`, `/api/grocery-items` |
| Budget | `/api/budgets`, `GET /api/budget/overview` |
| Goals | `GET/POST /api/goals`; `PATCH/DELETE /api/goals/{id}` |
| Recommendations | `/api/recommendations/*` |
| Chatbot | `/api/chat/*` |
| Admin | `GET /api/admin/users`; `PATCH /api/admin/users/{id}/status` and `/role` |

## Database

25 tables in six groups:

- **Accounts and security:** `roles`, `users`, `user_sessions`, `user_settings`
- **Preferences:** `dietary_preferences`, `user_dietary_preferences`, `recommendation_settings`
- **Recipes:** `ingredients`, `recipes`, `recipe_ingredients`, `recipe_favorites`
- **Planning and nutrition:** `meal_plans`, `calendar_entries`, `nutrition_logs`, `water_logs`, `goals`, `budgets`
- **Pantry and shopping:** `inventory_items`, `grocery_list_items`, `grocery_orders`, `grocery_order_items`
- **AI and alerts:** `recommendations`, `chat_sessions`, `chat_messages`, `notifications`

Key rules enforced: one role per user, suspended users cannot log in, cascading deletes of user data, range checks (calorie goal 500–10,000; 1–6 meals per day; 0–20 glasses of water), and one row per user/ingredient in the pantry.

## Security

- Passwords hashed with bcrypt (8–72 characters)
- Random UUID sessions in HttpOnly cookies that expire after 8 hours and can be revoked
- All values passed as SQL parameters; search text is escaped
- Every user route requires login and only touches the logged-in user's data
- Admin routes return `403` to non-admin users

## Team

**Group 5** — Fall 2026

| Name | Role |
|---|---|
| Brandon Sarkodie | Coordinator, test cases |
| Melissa Le | Implementation (frontend/backend), database, class diagram |
| Hamza Eldeib | Sequence and architectural modeling, GitHub project board |
| Joshua Opoku-Ware | Test fixes and updates |
| Joshua Sims | Use cases, use-case diagrams, problem statement |

**Guide:** Dr. Tushara Sadasivuni

## Future Improvements

- Rate limiting for failed login attempts
- Improved recipe search and filtering at scale
- Responsive design for mobile devices
- Expanded automated testing and error handling
- Additional security and performance work
