from django.urls import path

from . import views

urlpatterns = [
    path("", views.home, name="owner_home"),
    path("money/", views.money, name="owner_money"),
    path("stock/", views.stock, name="owner_stock"),
    path("govt/", views.govt, name="owner_govt"),
    path("profit/", views.profit, name="owner_profit"),
]
