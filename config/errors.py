"""Plain-language pages instead of the browser's bare error text."""
from django.http import HttpResponseServerError
from django.shortcuts import render


def _page(request, status, title, text):
    return render(request, "mill/error.html", {"title": title, "text": text}, status=status)


def not_found(request, exception):
    return _page(request, 404, "Page not found", "This record may have been deleted, or the address is wrong.")


def forbidden(request, exception):
    return _page(request, 403, "You can't open this page", str(exception) or "Ask a manager to do this for you.")


def csrf(request, reason=""):
    return _page(request, 403, "This page was open too long", "Nothing was saved. Go back, refresh the page and try again.")


def server_error(request):
    # No template or database here: it must work even when those are the problem.
    return HttpResponseServerError(
        '<!DOCTYPE html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        '<title>Something went wrong</title><body style="font:17px system-ui;max-width:32rem;margin:15vh auto;padding:0 1rem">'
        "<h1>MillDesk could not finish that</h1><p>Your saved records are safe. Go back and try again. "
        'If it happens again, tell the manager what you were doing.</p><p><a href="/">Go to Home</a></p>')
