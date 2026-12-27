"""Админ-панель библиотекаря: управление фондом и статистика."""

from __future__ import annotations

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import login_required

from forms.book import BookForm
from models import ROLE_LIBRARIAN
from services import BookService, ConflictError, LoanService, NotFoundError, SearchService, ValidationError
from .decorators import role_required


admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def _form_payload(form: BookForm) -> dict:
    return {
        "title": form.title.data,
        "author": form.author.data,
        "genre": form.genre.data,
        "description": form.description.data,
        "cover_url": form.cover_url.data,
        "year": form.year.data,
        "total_copies": form.total_copies.data,
    }


@admin_bp.get("/")
@login_required
@role_required(ROLE_LIBRARIAN)
def dashboard():
    return redirect(url_for("admin.books"))


@admin_bp.get("/books")
@login_required
@role_required(ROLE_LIBRARIAN)
def books():
    query = (request.args.get("q") or "").strip()[:200]
    page = request.args.get("page", 1, type=int) or 1
    pagination = SearchService.search(
        query=query,
        sort="new",
        page=page,
        per_page=current_app.config["ADMIN_BOOKS_PER_PAGE"],
    )
    loan_counts = LoanService.counts_by_book_ids(book.id for book in pagination.items)
    params = {"q": query} if query else {}
    return render_template(
        "admin/books.html",
        pagination=pagination,
        books=pagination.items,
        loan_counts=loan_counts,
        q=query,
        pagination_params=params,
        stats=LoanService.stats(),
    )


@admin_bp.route("/book/add", methods=["GET", "POST"])
@login_required
@role_required(ROLE_LIBRARIAN)
def add_book():
    form = BookForm()
    if form.validate_on_submit():
        try:
            book = BookService.create(_form_payload(form))
        except ValidationError as exc:
            flash(str(exc), "danger")
        else:
            flash(f"Книга «{book.title}» добавлена в фонд.", "success")
            return redirect(url_for("admin.books"))
    return render_template(
        "admin/book_form.html",
        form=form,
        book=None,
        mode="add",
        genres=SearchService.genres(),
    )


@admin_bp.route("/book/<int:book_id>/edit", methods=["GET", "POST"])
@login_required
@role_required(ROLE_LIBRARIAN)
def edit_book(book_id: int):
    book = BookService.get(book_id)
    form = BookForm(obj=book) if request.method == "GET" else BookForm()
    if request.method == "GET":
        form.cover_url.data = book.cover_url or ""

    if form.validate_on_submit():
        try:
            updated = BookService.update(book_id, _form_payload(form))
        except NotFoundError:
            abort(404)
        except ValidationError as exc:
            flash(str(exc), "danger")
        else:
            flash(f"Данные книги «{updated.title}» сохранены.", "success")
            return redirect(url_for("admin.books"))
    return render_template(
        "admin/book_form.html",
        form=form,
        book=book,
        mode="edit",
        genres=SearchService.genres(),
    )


@admin_bp.post("/book/<int:book_id>/delete")
@login_required
@role_required(ROLE_LIBRARIAN)
def delete_book(book_id: int):
    book = BookService.get(book_id)
    title = book.title
    try:
        BookService.delete(book_id)
    except ConflictError as exc:
        flash(str(exc), "warning")
    else:
        flash(f"Книга «{title}» удалена из фонда.", "success")
    return redirect(url_for("admin.books"))
