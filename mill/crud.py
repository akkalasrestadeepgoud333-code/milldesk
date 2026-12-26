"""One consistent list / add / edit / delete screen for every record type."""
import csv
from datetime import date

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import ProtectedError, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils.http import url_has_allowed_host_and_scheme

from .roles import manager_view, staff_view
from .templatetags.mill_tags import badge
from .utils import inr


def fmt(value, kind):
    if value is None or value == "":
        return "—"
    if kind == "money":
        return "₹" + inr(value)
    if kind == "qtl":
        return f"{value:,.3f}".rstrip("0").rstrip(".")
    if kind == "date":
        return value.strftime("%d %b %Y") if isinstance(value, date) else value
    if kind == "badge":
        return badge(value)
    if kind == "bool":
        return "Yes" if value else "No"
    return value


def safe_filter(qs, **cond):
    """A mistyped date or an old link simply isn't applied, instead of breaking the page."""
    try:
        return qs.filter(**cond), True
    except (ValueError, ValidationError):
        return qs, False


def csv_text(v):
    """Excel runs cells that start with = or @ as formulas; a leading quote keeps them as plain text."""
    v = "" if v is None else str(v)
    risky = v[:1] in ("=", "@", "\t", "\r") or (v[:1] in ("+", "-") and not v[1:].replace(".", "", 1).replace(" ", "").isdigit())
    return "'" + v if risky else v


def resolve(obj, accessor):
    if callable(accessor):
        return accessor(obj)
    v = obj
    for part in accessor.split("."):
        v = getattr(v, part, None)
        if v is None:
            return None
        if callable(v) and not hasattr(v, "all"):
            v = v()
    return v


class Crud:
    def __init__(self, model, form, slug, title, columns, *, search=(), filters=(), order=None, icon="file",
                 select=(), detail=None, subtitle="", new_label=None, can_add=True, manager_add=False,
                 total=None, date_field=None, exclude=None, tabs=(), csv_extra=()):
        self.model, self.form, self.slug, self.title = model, form, slug, title
        self.columns, self.search, self.filters = columns, search, filters
        self.order, self.icon, self.select, self.detail = order, icon, select, detail
        self.subtitle = subtitle
        self.new_label = new_label or f"New {model._meta.verbose_name}"
        self.exclude, self.tabs, self.csv_extra = exclude or {}, tabs, csv_extra
        self.can_add, self.manager_add, self.total, self.date_field = can_add, manager_add, total, date_field

    # -- helpers ------------------------------------------------------------
    def url_for(self, obj):
        if self.detail:
            return reverse(self.detail, args=[obj.pk])
        return reverse(f"{self.slug}_edit", args=[obj.pk])

    def records(self):
        return self.model.objects.exclude(**self.exclude) if self.exclude else self.model.objects.all()

    def queryset(self, request):
        qs = self.records()
        if self.select:
            qs = qs.select_related(*self.select)
        if self.model.__name__ == "MillingBatch":
            qs = qs.prefetch_related("outputs__product")
        if self.model.__name__ == "PaddyPurchase":
            qs = qs.annotate(_paid=Sum("payments__amount")).order_by(*self.model._meta.ordering)  # paid and balance for the whole page in one query
        if self.order:
            qs = qs.order_by(*self.order)
        q = request.GET.get("q", "").strip()
        if q and self.search:
            cond = Q()
            for f in self.search:
                cond |= Q(**{f"{f}__icontains": q})
            qs = qs.filter(cond)
        active = {}
        for field in self.filters:
            val = request.GET.get(field)
            if val not in (None, ""):
                qs, ok = safe_filter(qs, **{field: val})
                if ok:
                    active[field] = val
        if self.date_field:
            frm, to = request.GET.get("from"), request.GET.get("to")
            if frm:
                qs, _ = safe_filter(qs, **{f"{self.date_field}__gte": frm})
            if to:
                qs, _ = safe_filter(qs, **{f"{self.date_field}__lte": to})
        return qs, q, active

    def filter_options(self, active):
        out = []
        for field in self.filters:
            f = self.model._meta.get_field(field)
            if f.choices:
                choices = [c for c in f.choices if c[0] != self.exclude.get(field)]
            elif f.get_internal_type() == "BooleanField":
                choices = [("True", "Yes"), ("False", "No")]
            elif f.is_relation:
                choices = [(o.pk, str(o)) for o in f.related_model.objects.all()[:300]]
            else:
                continue
            out.append({"name": field, "label": f.verbose_name.capitalize(), "choices": choices,
                        "value": active.get(field, "")})
        return out

    # -- views --------------------------------------------------------------
    def list_view(self, request):
        qs, q, active = self.queryset(request)
        if request.GET.get("export") == "csv":
            return self.csv(qs)
        page = Paginator(qs, 50).get_page(request.GET.get("page"))
        rows = [{"url": self.url_for(o),
                 "cells": [fmt(resolve(o, c[1]), c[2] if len(c) > 2 else "text") for c in self.columns],
                 "kinds": [c[2] if len(c) > 2 else "text" for c in self.columns]} for o in page]
        total = None
        if self.total:
            label, fn = self.total
            total = (label, fn(qs))
        return render(request, "mill/list.html", {
            "crud": self, "page": page, "rows": rows, "q": q, "filters": self.filter_options(active),
            "headers": [(c[0], c[2] if len(c) > 2 else "text") for c in self.columns], "total": total,
            "date_from": request.GET.get("from", ""), "date_to": request.GET.get("to", ""),
            "querystring": request.GET.urlencode(),
        })

    def csv(self, qs):
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="{self.slug}-{date.today():%Y%m%d}.csv"'
        resp.write("﻿")  # so Excel opens Telugu/₹ correctly
        w = csv.writer(resp)
        fields = [f for f in self.model._meta.fields]
        w.writerow([f.verbose_name for f in fields] + [label for label, _ in self.csv_extra])
        for o in qs:
            row = []
            for f in fields:
                v = getattr(o, f.name)
                if f.choices:
                    v = getattr(o, f"get_{f.name}_display")()
                row.append(csv_text(v))
            row += [csv_text(resolve(o, accessor)) for _, accessor in self.csv_extra]
            w.writerow(row)
        return resp

    def form_view(self, request, pk=None):
        obj = get_object_or_404(self.records(), pk=pk) if pk else None
        form = self.form(request.POST or None, request.FILES or None, instance=obj)
        if request.method == "POST" and form.is_valid():
            o = form.save(commit=False)
            if not o.pk and hasattr(o, "created_by_id"):
                o.created_by = request.user
            o.save()
            form.save_m2m()
            messages.success(request, f"Saved {self.model._meta.verbose_name} “{o}”.")
            nxt = request.GET.get("next")
            if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
                return redirect(nxt)
            return redirect(self.url_for(o) if self.detail else reverse(f"{self.slug}_list"))
        return render(request, "mill/form.html", {
            "form": form, "obj": obj, "crud": self,
            "title": f"Edit {self.model._meta.verbose_name}" if obj else self.new_label,
            "back": reverse(f"{self.slug}_list"),
        })

    def delete_view(self, request, pk):
        obj = get_object_or_404(self.records(), pk=pk)
        if request.method == "POST":
            try:
                obj.delete()
                messages.success(request, f"Deleted “{obj}”.")
                return redirect(f"{self.slug}_list")
            except ProtectedError:
                messages.error(request, f"“{obj}” is used by other records, so it can't be deleted. "
                                        "Mark it inactive instead.")
                return redirect(self.url_for(obj))
        return render(request, "mill/confirm_delete.html", {"obj": obj, "back": self.url_for(obj)})

    def urls(self):
        add = manager_view(self.form_view) if self.manager_add else staff_view(self.form_view)
        pats = [
            path(f"{self.slug}/", staff_view(self.list_view), name=f"{self.slug}_list"),
            path(f"{self.slug}/<int:pk>/edit/", add, name=f"{self.slug}_edit"),
            path(f"{self.slug}/<int:pk>/delete/", manager_view(self.delete_view), name=f"{self.slug}_delete"),
        ]
        if self.can_add:
            pats.append(path(f"{self.slug}/new/", add, name=f"{self.slug}_new"))
        return pats
