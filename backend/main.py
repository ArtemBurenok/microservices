from fastapi import FastAPI, Depends, HTTPException, status, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from authx import AuthX, AuthXConfig
from passlib.context import CryptContext
from typing import List
import uuid

from database import get_db, create_tables, check_database_connection
from models import User, AIProduct
from schemas import UserCreate, UserResponse, UserUpdate, AIProductCreate, AIProductResponse, AIProductUpdate, \
    UserWithProductsResponse
from config import settings
from redis_client import redis_client

# Инициализация приложения
app = FastAPI(title="Auth API", version="1.0.0")

# Настройка CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Конфигурация AuthX
authx_config = AuthXConfig(
    JWT_SECRET_KEY=settings.SECRET_KEY,
    JWT_ALGORITHM=settings.ALGORITHM,
)

# Инициализация AuthX
security = AuthX(config=authx_config)

# Устанавливаем время жизни токенов после инициализации
security._access_expiration = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
security._refresh_expiration = settings.REFRESH_TOKEN_EXPIRE_MINUTES * 60

# Создаем отдельный контекст для хеширования паролей
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


# События запуска/остановки
@app.on_event("startup")
async def startup_event():
    await create_tables()
    await check_database_connection()
    # Проверка соединения с Redis
    if await redis_client.health_check():
        print("Redis connection successful")
    else:
        print("Redis connection failed")


# Вспомогательные функции
async def get_user_by_email(db: AsyncSession, email: str):
    result = await db.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def get_user_by_username(db: AsyncSession, username: str):
    result = await db.execute(select(User).where(User.username == username))
    return result.scalar_one_or_none()


async def get_user_by_id(db: AsyncSession, user_id: int):
    result = await db.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


async def get_user_with_products(db: AsyncSession, user_id: int):
    """Получение пользователя с продуктами (явная загрузка)"""
    from sqlalchemy.orm import selectinload

    result = await db.execute(
        select(User)
        .options(selectinload(User.ai_products))
        .where(User.id == user_id)
    )
    return result.scalar_one_or_none()


async def get_ai_product_by_id(db: AsyncSession, product_id: int):
    result = await db.execute(select(AIProduct).where(AIProduct.id == product_id))
    return result.scalar_one_or_none()


async def get_ai_product_by_name(db: AsyncSession, name: str, owner_id: int):
    result = await db.execute(
        select(AIProduct).where(
            AIProduct.name == name,
            AIProduct.owner_id == owner_id
        )
    )
    return result.scalar_one_or_none()


async def get_user_ai_products(db: AsyncSession, user_id: int):
    result = await db.execute(
        select(AIProduct).where(AIProduct.owner_id == user_id).order_by(AIProduct.created_at.desc())
    )
    return result.scalars().all()


async def get_public_ai_products(db: AsyncSession):
    result = await db.execute(
        select(AIProduct).where(
            AIProduct.is_public == True,
            AIProduct.is_active == True
        ).order_by(AIProduct.created_at.desc())
    )
    return result.scalars().all()


async def create_user(db: AsyncSession, user_data: UserCreate):
    # Проверяем, существует ли пользователь с таким email или username
    existing_email = await get_user_by_email(db, user_data.email)
    if existing_email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User with this email already exists"
        )

    existing_username = await get_user_by_username(db, user_data.username)
    if existing_username:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User with this username already exists"
        )

    # Хешируем пароль используя pwd_context
    hashed_password = pwd_context.hash(user_data.password)

    # Создаем пользователя
    db_user = User(
        email=user_data.email,
        username=user_data.username,
        hashed_password=hashed_password
    )

    db.add(db_user)
    await db.commit()
    await db.refresh(db_user)
    return db_user


async def create_ai_product(db: AsyncSession, product_data: AIProductCreate, owner_id: int):
    """Создание ИИ-продукта"""
    # Проверяем, существует ли продукт с таким именем у пользователя
    existing_product = await get_ai_product_by_name(db, product_data.name, owner_id)
    if existing_product:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="AI product with this name already exists for this user"
        )

    # Создаем продукт
    db_product = AIProduct(
        **product_data.model_dump(),
        owner_id=owner_id
    )

    db.add(db_product)
    await db.commit()
    await db.refresh(db_product)
    return db_product


# Middleware для проверки сессии
@app.middleware("http")
async def session_middleware(request: Request, call_next):
    session_id = request.cookies.get("session_id")
    user_id = None

    if session_id:
        user_id = await redis_client.get_session(session_id)

    request.state.user_id = user_id
    response = await call_next(request)
    return response


# Функция для получения текущего пользователя
async def get_current_user(request: Request, db: AsyncSession = Depends(get_db)):
    if not request.state.user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated"
        )

    user = await get_user_by_id(db, request.state.user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    return user


# Роуты
@app.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register_user(user_data: UserCreate, db: AsyncSession = Depends(get_db)):
    """Регистрация нового пользователя"""
    user = await create_user(db, user_data)
    return user


@app.post("/login", response_model=UserResponse)
async def login(
        response: Response,
        username: str,
        password: str,
        db: AsyncSession = Depends(get_db)
):
    """Аутентификация пользователя"""
    user = await get_user_by_username(db, username)
    if not user or not pwd_context.verify(password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User inactive",
        )

    # Создаем сессию в Redis
    session_id = str(uuid.uuid4())
    await redis_client.set_session(session_id, user.id, settings.SESSION_EXPIRE_MINUTES)

    # Устанавливаем cookie с сессией
    response.set_cookie(
        key="session_id",
        value=session_id,
        max_age=settings.SESSION_EXPIRE_MINUTES * 60,
        httponly=True,
        secure=False,  # True в production с HTTPS
        samesite="lax",
        path="/"
    )

    return user


@app.post("/logout")
async def logout(response: Response, request: Request):
    """Выход из системы"""
    session_id = request.cookies.get("session_id")
    if session_id:
        await redis_client.delete_session(session_id)

    # Удаляем cookie
    response.delete_cookie("session_id", path="/")
    return {"message": "Successfully logged out"}


@app.get("/me", response_model=UserResponse)
async def get_current_user_info(
        current_user: User = Depends(get_current_user),
):
    """Получение информации о текущем пользователе"""
    return current_user


@app.get("/users/me/with-products", response_model=UserWithProductsResponse)
async def get_current_user_with_products(
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    """Получение текущего пользователя с его ИИ-продуктами"""
    # Явно загружаем продукты
    from sqlalchemy.orm import selectinload

    result = await db.execute(
        select(User)
        .options(selectinload(User.ai_products))
        .where(User.id == current_user.id)
    )
    user_with_products = result.scalar_one()

    return user_with_products


@app.put("/me", response_model=UserResponse)
async def update_current_user(
        user_data: UserUpdate,
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    """Обновление информации о пользователе"""
    # Обновляем поля
    if user_data.email is not None:
        existing_user = await get_user_by_email(db, user_data.email)
        if existing_user and existing_user.id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email already taken"
            )
        current_user.email = user_data.email

    if user_data.username is not None:
        existing_user = await get_user_by_username(db, user_data.username)
        if existing_user and existing_user.id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Username already taken"
            )
        current_user.username = user_data.username

    if user_data.password is not None:
        current_user.hashed_password = pwd_context.hash(user_data.password)

    await db.commit()
    await db.refresh(current_user)
    return current_user


# Публичный endpoint для проверки
@app.get("/")
async def root():
    return {"message": "Auth API is working!"}


# Health check endpoint
@app.get("/health")
async def health_check():
    """Проверка здоровья приложения"""
    db_healthy = await check_database_connection()
    redis_healthy = await redis_client.health_check()

    return {
        "status": "healthy" if db_healthy and redis_healthy else "unhealthy",
        "database": "connected" if db_healthy else "disconnected",
        "redis": "connected" if redis_healthy else "disconnected"
    }


@app.post("/ai-products", response_model=AIProductResponse, status_code=status.HTTP_201_CREATED)
async def create_ai_product_endpoint(
        product_data: AIProductCreate,
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    """Создание нового ИИ-продукта"""
    product = await create_ai_product(db, product_data, current_user.id)
    return product


@app.get("/ai-products", response_model=List[AIProductResponse])
async def get_my_ai_products(
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    """Получение списка моих ИИ-продуктов"""
    products = await get_user_ai_products(db, current_user.id)
    return products


@app.get("/ai-products/public", response_model=List[AIProductResponse])
async def get_public_ai_products_endpoint(
        db: AsyncSession = Depends(get_db)
):
    """Получение списка публичных ИИ-продуктов"""
    products = await get_public_ai_products(db)
    return products


@app.get("/ai-products/{product_id}", response_model=AIProductResponse)
async def get_ai_product(
        product_id: int,
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    """Получение информации об ИИ-продукте"""
    product = await get_ai_product_by_id(db, product_id)
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="AI product not found"
        )

    # Проверяем доступ: либо продукт публичный, либо пользователь - владелец
    if not product.is_public and product.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied"
        )

    return product


@app.put("/ai-products/{product_id}", response_model=AIProductResponse)
async def update_ai_product(
        product_id: int,
        product_data: AIProductUpdate,
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    """Обновление информации об ИИ-продукте"""
    product = await get_ai_product_by_id(db, product_id)
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="AI product not found"
        )

    if product.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only update your own products"
        )

    # Обновляем поля
    update_data = product_data.dict(exclude_unset=True)
    for field, value in update_data.items():
        setattr(product, field, value)

    await db.commit()
    await db.refresh(product)
    return product


@app.delete("/ai-products/{product_id}")
async def delete_ai_product(
        product_id: int,
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    """Удаление ИИ-продукта"""
    product = await get_ai_product_by_id(db, product_id)
    if not product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="AI product not found"
        )

    if product.owner_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only delete your own products"
        )

    await db.delete(product)
    await db.commit()
    return {"message": "AI product deleted successfully"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
