from django.urls import path

from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('file/<str:token>/', views.download_file, name='download_file'),
]
