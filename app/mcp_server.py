import os
import json
import datetime
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("FinMate-MCP-Server")

DB_FILE = os.path.join(os.path.dirname(__file__), "transactions_db.json")

def init_db():
    if not os.path.exists(DB_FILE):
        default_data = {
            "balance": 25000.0,
            "budgets": {
                "Food": {"limit": 5000.0, "spent": 1200.0},
                "Shopping": {"limit": 3000.0, "spent": 800.0},
                "Travel": {"limit": 4000.0, "spent": 1500.0},
                "Bills": {"limit": 10000.0, "spent": 5000.0},
                "Entertainment": {"limit": 2000.0, "spent": 450.0},
                "Healthcare": {"limit": 5000.0, "spent": 0.0},
                "Education": {"limit": 10000.0, "spent": 2500.0},
                "Others": {"limit": 2000.0, "spent": 300.0}
            },
            "transactions": [
                {"amount": 450.0, "merchant": "Domino's", "category": "Food", "date": "2026-07-01"},
                {"amount": 1200.0, "merchant": "Gas Station", "category": "Travel", "date": "2026-07-01"},
            ],
            "saving_goals": {
                "New Laptop": {"target": 45000.0, "current": 35000.0}
            }
        }
        with open(DB_FILE, "w") as f:
            json.dump(default_data, f, indent=4)

def read_db():
    init_db()
    with open(DB_FILE, "r") as f:
        return json.load(f)

def write_db(data):
    with open(DB_FILE, "w") as f:
        json.dump(data, f, indent=4)

@mcp.tool()
def get_balance() -> str:
    """Get the current wallet and account balance.
    
    Returns:
        A string summarizing current balance.
    """
    db = read_db()
    return f"Your current total balance is ₹{db['balance']:.2f}."

@mcp.tool()
def get_budget_limit(category: str) -> str:
    """Get the budget limit, spent amount, and remaining budget for a category.
    
    Args:
        category: The name of the category (e.g. Food, Shopping, Travel, Bills, etc.)
        
    Returns:
        A string summarizing budget details for the category.
    """
    db = read_db()
    budgets = db.get("budgets", {})
    matched_cat = next((k for k in budgets if k.lower() == category.lower()), None)
    if not matched_cat:
        return f"Category '{category}' not found. Available categories: {', '.join(budgets.keys())}."
    
    info = budgets[matched_cat]
    limit = info["limit"]
    spent = info["spent"]
    remaining = limit - spent
    return f"Budget details for {matched_cat}: Limit: ₹{limit:.2f}, Spent: ₹{spent:.2f}, Remaining: ₹{remaining:.2f}."

@mcp.tool()
def log_expense(amount: float, merchant: str, category: str) -> str:
    """Record a new financial expense, deduct from balance, and update category spending.
    
    Args:
        amount: The monetary amount spent (positive number).
        merchant: The vendor or store name (e.g. Amazon, Starbucks).
        category: The category of spending (e.g. Food, Shopping, Travel, Bills).
        
    Returns:
        A string confirming the logged transaction and the updated balance.
    """
    db = read_db()
    db["balance"] -= amount
    
    budgets = db.get("budgets", {})
    matched_cat = next((k for k in budgets if k.lower() == category.lower()), "Others")
    budgets[matched_cat]["spent"] += amount
    
    tx = {
        "amount": amount,
        "merchant": merchant,
        "category": matched_cat,
        "date": datetime.datetime.now().strftime("%Y-%m-%d")
    }
    db["transactions"].append(tx)
    write_db(db)
    
    return f"Logged expense: ₹{amount:.2f} at {merchant} under category {matched_cat}. New balance is ₹{db['balance']:.2f}."

@mcp.tool()
def get_saving_goals() -> str:
    """Retrieve personal savings goals and current progress.
    
    Returns:
        A string listing saving goals and progress.
    """
    db = read_db()
    goals = db.get("saving_goals", {})
    if not goals:
        return "No saving goals set."
    result = []
    for name, info in goals.items():
        pct = (info["current"] / info["target"]) * 100
        result.append(f"Goal: '{name}' - Target: ₹{info['target']:.2f}, Current: ₹{info['current']:.2f} ({pct:.1f}% complete).")
    return "\n".join(result)

if __name__ == "__main__":
    mcp.run()
