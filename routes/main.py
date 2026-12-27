"""Публичные страницы: каталог, поиск, карточка книги, профиль и брони."""

from __future__ import annotations

from datetime import datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from extensions import db
from models import ACTIVE_LOAN_STATUSES, Book, Loan
from services import (
    ConflictError,
    LoanService,
    NotFoundError,
    PermissionDeniedError,
    SearchService,
)
from .utils import safe_next


main_bp = Blueprint("main", __name__)


@main_bp.get("/")
def index():
    page = request.args.get("page", 1, type=int) or 1
    pagination = SearchService.search(
        sort="new",
        page=page,
        per_page=current_app.config["BOOKS_PER_PAGE"],
    )
    return render_template(
        "index.html",
        pagination=pagination,
        books=pagination.items,
        pagination_params={},
        genres=SearchService.genres(),
        summary=SearchService.summary(),
        featured_books=SearchService.featured(limit=3),
    )


@main_bp.get("/search")
def search():
    query = (request.args.get("q") or "").strip()[:200]
    genre = (request.args.get("genre") or "").strip()[:80]
    only_available = request.args.get("available") == "1"
    sort = (request.args.get("sort") or "").strip().lower()
    if sort not in SearchService.ALLOWED_SORTS:
        sort = "relevance" if query else "new"
    page = request.args.get("page", 1, type=int) or 1

    pagination = SearchService.search(
        query=query,
        genre=genre,
        only_available=only_available,
        sort=sort,
        page=page,
        per_page=current_app.config["BOOKS_PER_PAGE"],
    )

    params = {}
    if query:
        params["q"] = query
    if genre:
        params["genre"] = genre
    if only_available:
        params["available"] = "1"
    params["sort"] = sort

    return render_template(
        "search.html",
        pagination=pagination,
        books=pagination.items,
        genres=SearchService.genres(),
        q=query,
        genre=genre,
        available=only_available,
        sort=sort,
        sort_options=SearchService.SORT_OPTIONS,
        pagination_params=params,
    )


@main_bp.get("/book/<int:book_id>")
def book_detail(book_id: int):
    book = db.session.get(Book, book_id)
    if book is None:
        abort(404)

    active_loan = None
    queue_position = None
    if current_user.is_authenticated:
        active_loan = db.session.scalar(
            select(Loan)
            .where(
                Loan.book_id == book.id,
                Loan.user_id == current_user.id,
                Loan.status.in_(ACTIVE_LOAN_STATUSES),
            )
            .order_by(Loan.created_at.desc(), Loan.id.desc())
            .limit(1)
        )
        if active_loan is not None and active_loan.status == Loan.STATUS_WAITING:
            queue_position = LoanService.get_queue_position(active_loan)

    return render_template(
        "book.html",
        book=book,
        active_loan=active_loan,
        queue_position=queue_position,
        queue_length=LoanService.queue_length(book.id),
        related_books=SearchService.related(book, limit=3),
    )


@main_bp.post("/reserve/<int:book_id>")
@login_required
def reserve(book_id: int):
    try:
        loan = LoanService.reserve(book_id, current_user.id)
    except NotFoundError:
        abort(404)
    except ConflictError as exc:
        flash(str(exc), "warning")
    else:
        if loan.status == Loan.STATUS_WAITING:
            position = LoanService.get_queue_position(loan)
            flash(
                f"Вы встали в очередь на книгу «{loan.book.title}». "
                f"Ваша позиция: {position or '—'}.",
                "info",
            )
        else:
            flash(
                f"Книга «{loan.book.title}» забронирована. "
                f"Вернуть её нужно до {loan.due_date.strftime('%d.%m.%Y')}.",
                "success",
            )
    return redirect(safe_next(url_for("main.book_detail", book_id=book_id)))


@main_bp.post("/cancel/<int:loan_id>")
@login_required
def cancel_loan(loan_id: int):
    try:
        loan = LoanService.cancel(loan_id, current_user)
    except NotFoundError:
        abort(404)
    except PermissionDeniedError:
        abort(403)
    except ConflictError as exc:
        flash(str(exc), "warning")
    else:
        flash(f"Заявка на книгу «{loan.book.title}» отменена.", "success")
    return redirect(safe_next(url_for("main.profile")))


@main_bp.post("/return/<int:loan_id>")
@login_required
def return_book(loan_id: int):
    try:
        loan = LoanService.return_book(loan_id, current_user)
    except NotFoundError:
        abort(404)
    except PermissionDeniedError:
        abort(403)
    except ConflictError as exc:
        flash(str(exc), "warning")
    else:
        flash(f"Книга «{loan.book.title}» возвращена в фонд.", "success")
    return redirect(safe_next(url_for("main.profile")))


@main_bp.get("/profile")
@login_required
def profile():
    loans = list(
        db.session.scalars(
            select(Loan)
            .options(joinedload(Loan.book))
            .where(Loan.user_id == current_user.id)
            .order_by(Loan.created_at.desc(), Loan.id.desc())
        ).all()
    )
    active_loans = [loan for loan in loans if loan.status in ACTIVE_LOAN_STATUSES]
    history = [loan for loan in loans if loan.status not in ACTIVE_LOAN_STATUSES]

    # Сначала брони, затем очередь; внутри группы — по сроку/дате создания.
    active_loans.sort(
        key=lambda loan: (
            0 if loan.status == Loan.STATUS_RESERVED else 1,
            loan.due_date or datetime.max,
            loan.created_at,
            loan.id,
        )
    )
    positions = {
        loan.id: LoanService.get_queue_position(loan)
        for loan in active_loans
        if loan.status == Loan.STATUS_WAITING
    }

    return render_template(
        "profile.html",
        active_loans=active_loans,
        history=history,
        positions=positions,
        reserved_count=sum(1 for loan in active_loans if loan.status == Loan.STATUS_RESERVED),
        waiting_count=sum(1 for loan in active_loans if loan.status == Loan.STATUS_WAITING),
        overdue_count=sum(1 for loan in active_loans if loan.is_overdue),
    )
