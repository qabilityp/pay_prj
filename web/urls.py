from django.urls import path

from api.views import create_fondy_payment, fondy_callback, payment_success
from .views import home, participant_public, test

urlpatterns = [
    path('', home, name='home'),
    path('test', test, name='home'),
    path('p/<uuid:token>/', participant_public, name='participant-public'),
    path("create-fondy-payment/", create_fondy_payment, name="create-fondy-payment"),
    path('payment/fondy-callback/', fondy_callback, name='fondy_callback'),
    path('payment/success/', payment_success, name='payment_success'),

]
