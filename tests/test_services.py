from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from extensions import db
from models import Book, Loan
from models.book import utcnow
from services import (
    BookService,
    ConflictError,
    LoanService,
    NotFoundError,
    PermissionDeniedError,
    SearchService,
    ValidationError,
)


def test_search_finds_title_author_genre_and_multiple_words(app, sample_books):
    by_title = SearchService.search("hobbit")
    assert by_title.total == 2
    assert {book.title for book in by_title.items} == {
        "The Hobbit",
        "The Hobbit. Хоббит, или Туда и обратно",
    }

    by_author = SearchService.search("austen")
    assert [book.title for book in by_author.items] == ["Pride and Prejudice"]

    by_genre = SearchService.search("фэнтези")
    assert by_genre.total == 2

    # Слова могут находиться в разных полях: title + author.
    mixed = SearchService.search("tolkien hobbit")
    assert [book.title for book in mixed.items] == ["The Hobbit"]

    # Поиск не зависит от регистра, в том числе для кириллицы.
    assert SearchService.search("ХОББИТ").total == 1
    assert SearchService.search("ТОЛКИН").total == 1


def test_search_escapes_like_wildcards(app, sample_books):
    book = BookService.create(
        {
            "title": "100% Python",
            "author": "Test Author",
            "genre": "Наука",
            "total_copies": 1,
        }
    )
    assert [item.id for item in SearchService.search("%").items] == [book.id]
    assert SearchService.search("_").total == 0


def test_search_filters_availability_genre_and_sorting(app, sample_books):
    sample_books.dune.available_copies = 0
    db.session.commit()

    assert SearchService.search(genre="Фантастика").total == 1
    available = SearchService.search(only_available=True)
    assert available.total == 3
    assert all(book.available_copies > 0 for book in available.items)

    by_title = SearchService.search(sort="title", per_page=10)
    titles = [book.title for book in by_title.items]
    assert titles == sorted(titles, key=str.casefold)

    by_available = SearchService.search(sort="available", per_page=10)
    assert by_available.items[-1].title == "Dune"
    assert SearchService.search(sort="неизвестная-сортировка").total == 4

    page = SearchService.search(per_page=2, page=2)
    assert page.total == 4
    assert page.pages == 2
    assert len(page.items) == 2
    assert SearchService.search(per_page=2, page=99).items == []


def test_genres_summary_featured_and_related(app, sample_books):
    assert SearchService.genres() == ["Классика", "Фантастика", "Фэнтези"]
    summary = SearchService.summary()
    assert summary == {
        "books_total": 4,
        "copies_total": 7,
        "available_total": 7,
        "genres_total": 3,
    }
    assert len(SearchService.featured(3)) == 3
    related = SearchService.related(sample_books.hobbit)
    assert [book.id for book in related] == [sample_books.hobbit_ru.id]


def test_reserve_uses_copies_then_forms_queue(app, users, sample_books):
    book = sample_books.hobbit_ru  # один экземпляр
    before = utcnow()
    first = LoanService.reserve(book.id, users.reader.id)
    assert first.status == Loan.STATUS_RESERVED
    assert book.available_copies == 0
    assert first.reserved_at is not None
    assert before + timedelta(days=13, hours=23) < first.due_date < before + timedelta(days=14, minutes=1)

    second = LoanService.reserve(book.id, users.other.id)
    third = LoanService.reserve(book.id, users.librarian.id)
    assert second.status == Loan.STATUS_WAITING
    assert second.reserved_at is None and second.due_date is None
    assert LoanService.get_queue_position(second) == 1
    assert LoanService.get_queue_position(third) == 2
    assert LoanService.queue_length(book.id) == 2

    with pytest.raises(ConflictError, match="уже забронирована"):
        LoanService.reserve(book.id, users.reader.id)
    with pytest.raises(ConflictError, match="уже стоите в очереди"):
        LoanService.reserve(book.id, users.other.id)
    with pytest.raises(NotFoundError):
        LoanService.reserve(99999, users.reader.id)


def test_return_and_cancel_automatically_promote_queue(app, users, sample_books):
    book = sample_books.hobbit_ru
    first = LoanService.reserve(book.id, users.reader.id)
    second = LoanService.reserve(book.id, users.other.id)
    third = LoanService.reserve(book.id, users.librarian.id)

    returned = LoanService.return_book(first.id, users.reader)
    assert returned.status == Loan.STATUS_RETURNED
    assert returned.returned_at is not None

    db.session.refresh(second)
    db.session.refresh(third)
    db.session.refresh(book)
    assert second.status == Loan.STATUS_RESERVED
    assert second.reserved_at is not None and second.due_date is not None
    assert third.status == Loan.STATUS_WAITING
    assert LoanService.get_queue_position(third) == 1
    assert book.available_copies == 0

    cancelled = LoanService.cancel(second.id, users.other)
    assert cancelled.status == Loan.STATUS_CANCELLED
    db.session.refresh(third)
    db.session.refresh(book)
    assert third.status == Loan.STATUS_RESERVED
    assert third.due_date is not None
    assert book.available_copies == 0

    LoanService.return_book(third.id, users.librarian)
    db.session.refresh(book)
    assert book.available_copies == book.total_copies
    assert book.reserved_count == 0 and book.waiting_count == 0


def test_cancel_waiting_permissions_and_closed_loan_errors(app, users, sample_books):
    book = sample_books.hobbit_ru
    reserved = LoanService.reserve(book.id, users.reader.id)
    waiting = LoanService.reserve(book.id, users.other.id)

    with pytest.raises(PermissionDeniedError):
        LoanService.cancel(waiting.id, users.reader)
    with pytest.raises(PermissionDeniedError):
        LoanService.return_book(reserved.id, users.other.id)

    cancelled = LoanService.cancel(waiting.id, users.other.id)
    assert cancelled.status == Loan.STATUS_CANCELLED
    assert book.available_copies == 0
    assert LoanService.get_queue_position(cancelled) is None

    with pytest.raises(ConflictError, match="уже отменена"):
        LoanService.cancel(waiting.id, users.other)

    fresh_waiting = LoanService.reserve(book.id, users.librarian.id)
    with pytest.raises(ConflictError, match="ещё не выдана"):
        LoanService.return_book(fresh_waiting.id, users.librarian)
    with pytest.raises(NotFoundError):
        LoanService.return_book(99999, users.reader)
    LoanService.cancel(fresh_waiting.id, users.librarian)

    # Библиотекарь может закрыть чужую бронь через сервис.
    LoanService.cancel(reserved.id, users.librarian)
    db.session.refresh(book)
    assert book.available_copies == 1


def test_book_service_validation_and_crud(app, users, sample_books):
    with pytest.raises(ValidationError, match="название"):
        BookService.create({"title": "   ", "author": "A", "genre": "B"})
    with pytest.raises(ValidationError, match="http"):
        BookService.create(
            {"title": "Книга", "author": "A", "genre": "B", "cover_url": "javascript:alert(1)"}
        )
    with pytest.raises(ValidationError, match="от 1 до 100"):
        BookService.create({"title": "Книга", "author": "A", "genre": "B", "total_copies": 0})
    with pytest.raises(ValidationError, match="Год"):
        BookService.create({"title": "Книга", "author": "A", "genre": "B", "year": 9999})

    created = BookService.create(
        {
            "title": "  Новая книга  ",
            "author": " Автор ",
            "genre": " Проза ",
            "year": 2020,
            "total_copies": 3,
        }
    )
    assert (created.title, created.author, created.genre) == ("Новая книга", "Автор", "Проза")
    assert created.available_copies == created.total_copies == 3

    updated = BookService.update(
        created.id,
        {
            "title": "Обновлённая книга",
            "author": "Автор",
            "genre": "Проза",
            "year": 2021,
            "total_copies": 5,
        },
    )
    assert updated.title == "Обновлённая книга"
    assert updated.total_copies == 5 and updated.available_copies == 5

    BookService.delete(created.id)
    assert db.session.get(Book, created.id) is None
    with pytest.raises(NotFoundError):
        BookService.get(created.id)


def test_editing_copies_respects_loans_and_promotes_queue(app, users, sample_books):
    book = sample_books.hobbit  # 2 экземпляра
    LoanService.reserve(book.id, users.reader.id)
    LoanService.reserve(book.id, users.other.id)
    LoanService.reserve(book.id, users.librarian.id)

    with pytest.raises(ValidationError, match="Нельзя уменьшить фонд"):
        BookService.update(
            book.id,
            {"title": book.title, "author": book.author, "genre": book.genre, "total_copies": 1},
        )

    # Увеличили фонд до 3: один новый экземпляр сразу уходит первому в очереди.
    updated = BookService.update(
        book.id,
        {"title": book.title, "author": book.author, "genre": book.genre, "total_copies": 3},
    )
    assert updated.total_copies == 3
    assert updated.reserved_count == 3
    assert updated.available_copies == 0
    assert updated.waiting_count == 0

    # Уменьшать ниже числа броней по-прежнему нельзя.
    with pytest.raises(ValidationError, match="\\(3\\)"):
        BookService.update(
            book.id,
            {"title": book.title, "author": book.author, "genre": book.genre, "total_copies": 2},
        )


def test_delete_book_with_active_loans_is_forbidden(app, users, sample_books):
    book = sample_books.hobbit_ru
    loan = LoanService.reserve(book.id, users.reader.id)
    loan_id = loan.id
    with pytest.raises(ConflictError, match="Нельзя удалить"):
        BookService.delete(book.id)
    assert db.session.get(Book, book.id) is not None

    LoanService.cancel(loan.id, users.reader)
    BookService.delete(book.id)
    assert db.session.get(Book, book.id) is None
    remaining = db.session.scalar(select(func.count(Loan.id)).where(Loan.id == loan_id))
    assert remaining == 0  # история удалена каскадно вместе с книгой


def test_stats_are_consistent_after_operations(app, users, sample_books):
    book = sample_books.hobbit_ru
    first = LoanService.reserve(book.id, users.reader.id)
    LoanService.reserve(book.id, users.other.id)
    first.due_date = utcnow() - timedelta(days=1)
    db.session.commit()

    stats = LoanService.stats()
    assert stats["books_total"] == 4
    assert stats["copies_total"] == 7
    assert stats["available_total"] == 6
    assert stats["reserved_total"] == 1
    assert stats["waiting_total"] == 1
    assert stats["overdue_total"] == 1
    assert stats["users_total"] == 3


def test_counts_by_book_ids_aggregates_reserved_and_waiting(app, users, sample_books):
    book = sample_books.hobbit_ru
    LoanService.reserve(book.id, users.reader.id)
    LoanService.reserve(book.id, users.other.id)
    LoanService.reserve(book.id, users.librarian.id)

    counts = LoanService.counts_by_book_ids([book.id, sample_books.dune.id, 99999])
    assert counts[book.id] == {"reserved": 1, "waiting": 2}
    assert counts[sample_books.dune.id] == {"reserved": 0, "waiting": 0}
    assert counts[99999] == {"reserved": 0, "waiting": 0}
    assert LoanService.counts_by_book_ids([]) == {}
