from pydantic import BaseModel, EmailStr, HttpUrl
from datetime import datetime
from typing import Optional, List


class UserBase(BaseModel):
    email: EmailStr
    username: str


class UserCreate(UserBase):
    password: str


class UserUpdate(BaseModel):
    email: Optional[EmailStr] = None
    username: Optional[str] = None
    password: Optional[str] = None


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class TokenPayload(BaseModel):
    sub: str
    exp: int


class AIProductBase(BaseModel):
    name: str
    description: Optional[str] = None
    category: str
    api_endpoints: Optional[str] = None
    is_public: bool = False


class AIProductCreate(AIProductBase):
    pass


class AIProductUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    api_endpoints: Optional[str] = None
    is_public: Optional[bool] = None
    is_active: Optional[bool] = None


class AIProductResponse(AIProductBase):
    id: int
    owner_id: int
    is_active: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_atributes = True


class UserResponse(UserBase):
    id: int
    is_active: bool
    is_superuser: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class UserWithProductsResponse(UserResponse):
    ai_products: List['AIProductResponse'] = []

    class Config:
        from_attributes = True


UserWithProductsResponse.update_forward_refs()
