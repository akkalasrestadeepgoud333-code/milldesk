from .roles import role_of


def mill_context(request):
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {}
    from .models import CompanyProfile
    role = role_of(request.user)
    def reminder_count():  # evaluated only when a template shows it
        from .services import reminders
        return sum(1 for r in reminders() if r["level"] == "red")

    return {"company": CompanyProfile.get(), "role": role, "is_manager": role == "Manager",
            "reminder_count": reminder_count,
            "whatsapp_after": request.session.pop("whatsapp_after", None)}
