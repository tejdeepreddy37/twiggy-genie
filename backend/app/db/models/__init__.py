"""ORM model registry exporting Base and all application tables."""

from app.db.base import Base
from app.db.models.cart import Cart, CartItem
from app.db.models.catalog import Dish, Restaurant
from app.db.models.order import Order, OrderConfirmation, OrderItem
from app.db.models.session import ConversationMessage, ConversationSession
from app.db.models.user import User, UserProfile

__all__ = [
    "Base",
    "User",
    "UserProfile",
    "Restaurant",
    "Dish",
    "Cart",
    "CartItem",
    "ConversationSession",
    "ConversationMessage",
    "OrderConfirmation",
    "Order",
    "OrderItem",
]
