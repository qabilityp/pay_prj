from django.urls import path
from .views import (
    CategoryListView,
    SessionCreateView, SessionDetailUpdateView,
    ParticipantListCreateView, ParticipantDetailView,
    session_compute, session_generate_links, ParticipantLinkView, create_fondy_payment, fondy_callback, payment_success
)
from .views_osm import GeocodeProxy, RouteProxy


urlpatterns = [
    path('categories/', CategoryListView.as_view(), name='category-list'),

    path('sessions/', SessionCreateView.as_view(), name='session-create'),
    path('sessions/<int:pk>/', SessionDetailUpdateView.as_view(), name='session-detail'),

    path('sessions/<int:session_id>/participants/', ParticipantListCreateView.as_view(), name='participant-list-create'),
    path('sessions/<int:session_id>/participants/<int:pk>/', ParticipantDetailView.as_view(), name='participant-detail'),

    path('sessions/<int:pk>/compute/', session_compute, name='session-compute'),
    path('sessions/<int:pk>/links/', session_generate_links, name='session-generate-links'),

    path('links/<uuid:token>/', ParticipantLinkView.as_view(), name='participant-link'),

    path("geocode/", GeocodeProxy.as_view(), name="geocode"),
    path("route/",   RouteProxy.as_view(),   name="route"),

    path('create-fondy-payment/', create_fondy_payment, name='create_fondy_payment'),
    path('payment/fondy-callback/', fondy_callback, name='fondy_callback'),
    path('payment/success/', payment_success, name='payment_success'),

]
