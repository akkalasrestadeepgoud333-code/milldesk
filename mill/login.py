"""Login that slows down password guessing: 8 wrong tries lock that login ID on that device for 5 minutes."""
from django.contrib.auth.views import LoginView
from django.core.cache import cache

TRIES, LOCK_SECONDS = 8, 300


class MillLoginView(LoginView):
    def _key(self):
        who = self.request.POST.get("username", "").strip().lower()[:150]
        return f"login:{self.request.META.get('REMOTE_ADDR', '')}:{who.encode().hex()}"

    def post(self, request, *args, **kwargs):
        if cache.get(self._key(), 0) >= TRIES:
            return self.render_to_response(self.get_context_data(form=self.get_form_class()(request), locked=True), status=429)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        cache.set(self._key(), cache.get(self._key(), 0) + 1, LOCK_SECONDS)
        return super().form_invalid(form)

    def form_valid(self, form):
        cache.delete(self._key())
        return super().form_valid(form)
