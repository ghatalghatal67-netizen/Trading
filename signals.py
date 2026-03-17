from fastapi import APIRouter, HTTPException, status, Depends, Query
from app.models.signal import SignalCreate, SignalInDB, SignalUpdate
from app.db.database import get_db
from app.api.deps import get_current_active_user, require_creator_or_admin
from app.services.notification import send_bulk_push_notifications
from bson import ObjectId
from datetime import datetime, timezone

router = APIRouter(prefix="/api/signals", tags=["Signals"])


def signal_helper(s: dict) -> dict:
    s["_id"] = str(s["_id"])
    return s


@router.get("/")
async def list_signals(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, le=100),
    current_user=Depends(get_current_active_user),
):
    """
    Public feed; premium signal details are hidden for free users.
    """
    db = get_db()
    cursor = db.signals.find().sort("created_at", -1).skip(skip).limit(limit)
    signals = []
    is_subscriber = current_user.get("subscription_status") == "active"
    is_creator_or_admin = current_user.get("role") in ("creator", "admin")

    async for sig in cursor:
        sig = signal_helper(sig)
        if sig.get("is_premium") and not (is_subscriber or is_creator_or_admin):
            # Mask sensitive fields for free users
            sig["entry_price"] = None
            sig["target_price"] = None
            sig["stop_loss"] = None
            sig["description"] = "🔒 Subscribe to unlock this signal."
        signals.append(sig)
    return signals


@router.get("/{signal_id}")
async def get_signal(signal_id: str, current_user=Depends(get_current_active_user)):
    db = get_db()
    if not ObjectId.is_valid(signal_id):
        raise HTTPException(status_code=400, detail="Invalid signal ID")
    sig = await db.signals.find_one({"_id": ObjectId(signal_id)})
    if not sig:
        raise HTTPException(status_code=404, detail="Signal not found")
    sig = signal_helper(sig)
    is_subscriber = current_user.get("subscription_status") == "active"
    is_creator_or_admin = current_user.get("role") in ("creator", "admin")
    if sig.get("is_premium") and not (is_subscriber or is_creator_or_admin):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Subscribe to view this premium signal",
        )
    return sig


@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_signal(
    signal_in: SignalCreate,
    current_user=Depends(require_creator_or_admin),
):
    db = get_db()
    doc = signal_in.model_dump()
    doc["creator_id"] = str(current_user["_id"])
    doc["creator_name"] = current_user["name"]
    doc["status"] = "active"
    doc["created_at"] = datetime.now(timezone.utc)
    doc["updated_at"] = None

    result = await db.signals.insert_one(doc)
    doc["_id"] = str(result.inserted_id)

    # --- Push notification to all subscribers ---
    subscribers = db.users.find(
        {"subscription_status": "active", "expo_push_token": {"$ne": None}},
        {"expo_push_token": 1},
    )
    tokens = [u["expo_push_token"] async for u in subscribers if u.get("expo_push_token")]

    if tokens:
        emoji = "🟢" if signal_in.action == "BUY" else "🔴" if signal_in.action == "SELL" else "🟡"
        await send_bulk_push_notifications(
            tokens=tokens,
            title=f"{emoji} New Signal: {signal_in.symbol}",
            body=f"{signal_in.action} @ ₹{signal_in.entry_price} | Target: ₹{signal_in.target_price}",
            data={"signal_id": doc["_id"], "type": "new_signal"},
        )

    return doc


@router.patch("/{signal_id}")
async def update_signal(
    signal_id: str,
    update: SignalUpdate,
    current_user=Depends(require_creator_or_admin),
):
    db = get_db()
    if not ObjectId.is_valid(signal_id):
        raise HTTPException(status_code=400, detail="Invalid signal ID")
    update_data = {k: v for k, v in update.model_dump().items() if v is not None}
    update_data["updated_at"] = datetime.now(timezone.utc)
    result = await db.signals.update_one(
        {"_id": ObjectId(signal_id)}, {"$set": update_data}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Signal not found")
    return {"message": "Signal updated"}


@router.delete("/{signal_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_signal(
    signal_id: str,
    current_user=Depends(require_creator_or_admin),
):
    db = get_db()
    if not ObjectId.is_valid(signal_id):
        raise HTTPException(status_code=400, detail="Invalid signal ID")
    result = await db.signals.delete_one({"_id": ObjectId(signal_id)})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Signal not found")
