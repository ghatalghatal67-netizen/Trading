from fastapi import APIRouter, HTTPException, status, Depends
from fastapi.security import OAuth2PasswordRequestForm
from app.models.user import UserCreate, UserInDB, UserPublic, UserUpdatePushToken
from app.core.security import get_password_hash, verify_password, create_access_token
from app.db.database import get_db
from app.api.deps import get_current_active_user
from datetime import datetime, timezone

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def user_helper(user: dict) -> dict:
    user["_id"] = str(user["_id"])
    return user


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(user_in: UserCreate):
    db = get_db()
    existing = await db.users.find_one({"email": user_in.email})
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )
    hashed = get_password_hash(user_in.password)
    user_doc = {
        "name": user_in.name,
        "email": user_in.email,
        "phone": user_in.phone,
        "role": user_in.role if user_in.role in ("user", "creator") else "user",
        "hashed_password": hashed,
        "is_active": True,
        "subscription_status": "free",
        "subscription_plan": None,
        "subscription_end": None,
        "expo_push_token": None,
        "created_at": datetime.now(timezone.utc),
    }
    result = await db.users.insert_one(user_doc)
    user_doc["_id"] = str(result.inserted_id)
    token = create_access_token({"sub": str(result.inserted_id)})
    return {"access_token": token, "token_type": "bearer", "user": user_helper(user_doc)}


@router.post("/login")
async def login(form_data: OAuth2PasswordRequestForm = Depends()):
    db = get_db()
    user = await db.users.find_one({"email": form_data.username})
    if not user or not verify_password(form_data.password, user["hashed_password"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.get("is_active", True):
        raise HTTPException(status_code=400, detail="Account is deactivated")

    token = create_access_token({"sub": str(user["_id"])})
    return {"access_token": token, "token_type": "bearer", "user": user_helper(user)}


@router.get("/me")
async def get_me(current_user=Depends(get_current_active_user)):
    return user_helper(current_user)


@router.put("/push-token")
async def update_push_token(
    body: UserUpdatePushToken,
    current_user=Depends(get_current_active_user),
):
    db = get_db()
    from bson import ObjectId
    await db.users.update_one(
        {"_id": ObjectId(str(current_user["_id"]))},
        {"$set": {"expo_push_token": body.expo_push_token}},
    )
    return {"message": "Push token updated"}
