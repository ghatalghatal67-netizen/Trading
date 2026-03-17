from fastapi import APIRouter, HTTPException, Depends
from app.models.subscription import PaymentOrder, PaymentVerify, SubscriptionPlan
from app.db.database import get_db
from app.api.deps import get_current_active_user
from app.services.razorpay_service import create_order, verify_payment_signature
from app.services.notification import send_push_notification
from app.core.config import settings
from bson import ObjectId
from datetime import datetime, timedelta, timezone
import uuid

router = APIRouter(prefix="/api/payments", tags=["Payments"])

# ── Hardcoded plans (move to DB later) ───────────────────────────────────────
PLANS: dict[str, SubscriptionPlan] = {
    "monthly": SubscriptionPlan(
        name="Monthly Pro",
        price=49900,       # ₹499 in paise
        duration_days=30,
        description="Full access to all premium signals for 30 days",
    ),
    "quarterly": SubscriptionPlan(
        name="Quarterly Pro",
        price=129900,      # ₹1299
        duration_days=90,
        description="Full access to all premium signals for 90 days",
    ),
    "annually": SubscriptionPlan(
        name="Annual Pro",
        price=399900,      # ₹3999
        duration_days=365,
        description="Full access to all premium signals for 1 year",
    ),
}


@router.get("/plans")
async def get_plans():
    return [{"id": k, **v.model_dump()} for k, v in PLANS.items()]


@router.post("/create-order", response_model=PaymentOrder)
async def create_payment_order(
    plan_id: str,
    current_user=Depends(get_current_active_user),
):
    plan = PLANS.get(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")

    receipt = f"rcpt_{str(current_user['_id'])[:8]}_{uuid.uuid4().hex[:8]}"
    try:
        order = create_order(plan.price, receipt)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Razorpay error: {str(e)}")

    return PaymentOrder(
        razorpay_order_id=order["id"],
        amount=plan.price,
        currency="INR",
        key_id=settings.RAZORPAY_KEY_ID,
    )


@router.post("/verify")
async def verify_payment(
    body: PaymentVerify,
    current_user=Depends(get_current_active_user),
):
    is_valid = verify_payment_signature(
        body.razorpay_order_id,
        body.razorpay_payment_id,
        body.razorpay_signature,
    )
    if not is_valid:
        raise HTTPException(status_code=400, detail="Invalid payment signature")

    db = get_db()
    now = datetime.now(timezone.utc)
    end_date = now + timedelta(days=body.duration_days)

    # Update user subscription
    await db.users.update_one(
        {"_id": ObjectId(str(current_user["_id"]))},
        {
            "$set": {
                "subscription_status": "active",
                "subscription_plan": body.plan_name,
                "subscription_end": end_date,
            }
        },
    )

    # Record payment
    await db.subscriptions.insert_one(
        {
            "user_id": str(current_user["_id"]),
            "plan_name": body.plan_name,
            "razorpay_order_id": body.razorpay_order_id,
            "razorpay_payment_id": body.razorpay_payment_id,
            "status": "active",
            "start_date": now,
            "end_date": end_date,
            "created_at": now,
        }
    )

    # Send confirmation push notification
    token = current_user.get("expo_push_token")
    if token:
        await send_push_notification(
            token=token,
            title="🎉 Subscription Activated!",
            body=f"Your {body.plan_name} is active until {end_date.strftime('%d %b %Y')}.",
        )

    return {
        "message": "Payment verified and subscription activated",
        "subscription_end": end_date.isoformat(),
    }


@router.get("/my-subscription")
async def my_subscription(current_user=Depends(get_current_active_user)):
    return {
        "subscription_status": current_user.get("subscription_status"),
        "subscription_plan": current_user.get("subscription_plan"),
        "subscription_end": current_user.get("subscription_end"),
    }
