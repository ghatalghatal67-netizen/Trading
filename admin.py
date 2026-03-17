from fastapi import APIRouter, HTTPException, Depends, Query
from app.db.database import get_db
from app.api.deps import require_admin
from bson import ObjectId

router = APIRouter(prefix="/api/admin", tags=["Admin"])


def _str_id(doc):
    if doc and "_id" in doc:
        doc["_id"] = str(doc["_id"])
    return doc


@router.get("/users")
async def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, le=200),
    _=Depends(require_admin),
):
    db = get_db()
    users = []
    async for u in db.users.find({}, {"hashed_password": 0}).skip(skip).limit(limit):
        users.append(_str_id(u))
    return users


@router.patch("/users/{user_id}/role")
async def update_user_role(
    user_id: str,
    role: str,
    _=Depends(require_admin),
):
    if role not in ("user", "creator", "admin"):
        raise HTTPException(status_code=400, detail="Invalid role")
    db = get_db()
    result = await db.users.update_one(
        {"_id": ObjectId(user_id)}, {"$set": {"role": role}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="User not found")
    return {"message": f"Role updated to {role}"}


@router.patch("/users/{user_id}/toggle-active")
async def toggle_user_active(user_id: str, _=Depends(require_admin)):
    db = get_db()
    user = await db.users.find_one({"_id": ObjectId(user_id)})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    new_status = not user.get("is_active", True)
    await db.users.update_one(
        {"_id": ObjectId(user_id)}, {"$set": {"is_active": new_status}}
    )
    return {"message": f"User {'activated' if new_status else 'deactivated'}"}


@router.get("/stats")
async def platform_stats(_=Depends(require_admin)):
    db = get_db()
    total_users = await db.users.count_documents({})
    active_subscribers = await db.users.count_documents({"subscription_status": "active"})
    total_signals = await db.signals.count_documents({})
    total_revenue_cursor = db.subscriptions.aggregate([
        {"$match": {"status": "active"}},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}}},
    ])
    revenue_data = await total_revenue_cursor.to_list(length=1)
    total_revenue = revenue_data[0]["total"] if revenue_data else 0

    return {
        "total_users": total_users,
        "active_subscribers": active_subscribers,
        "total_signals": total_signals,
        "total_revenue_paise": total_revenue,
        "total_revenue_inr": total_revenue / 100,
    }
