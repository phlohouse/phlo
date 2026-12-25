"""What phlo takes for personal data, by the name of a column and by its values."""

from __future__ import annotations

import datetime

import pytest

from phlo.security.personal_data import look, suggested_mask

CARDS = ["4111 1111 1111 1111", "5500-0000-0000-0004", "340000000000009", "6011000000000004"]
PHONES = ["+44 20 7946 0958", "(212) 555-0147", "07700 900123", "+1-202-555-0175"]


def kind(table: str, column: str, values=None, type_name: str = "varchar") -> str | None:
    found = look(table, column, type_name, values)
    return found.kind if found else None


@pytest.mark.parametrize(
    ("column", "expected"),
    [
        ("email", "email"),
        ("customerEmail", "email"),
        ("CONTACT_EMAIL_ADDRESS", "email"),
        ("ip_address", "ip_address"),
        ("ipv4", "ip_address"),
        ("mobile_number", "phone"),
        ("phone2", "phone"),
        ("firstname", "name"),
        ("surname", "name"),
        ("firstnames", "name"),
        ("phonenumbers", "phone"),
        ("birthdates", "date_of_birth"),
        ("emailaddresses", "email"),
        ("customer_name", "name"),
        ("user_name", "username"),
        ("dob", "date_of_birth"),
        ("dateOfBirth", "date_of_birth"),
        ("address_line_1", "address"),
        ("billing_addresses", "address"),
        ("post_code", "postcode"),
        ("zip", "postcode"),
        ("ssn", "national_id"),
        ("national_id", "national_id"),
        ("iban", "iban"),
        ("credit_card_number", "card_number"),
        ("gender", "about_a_person"),
        # These say something about personal data, and hold none.
        ("email_verified_at", None),
        ("is_email_verified", None),
        ("phone_type", None),
        ("address_id", None),
        ("card_number_last4", None),
        ("email_status", None),
        ("mac_address", None),
        ("product_name", None),
        ("order_id", None),
        ("price", None),
        ("relation", None),
        ("recipe", None),
    ],
)
def test_a_name_says_what_a_column_holds(column: str, expected: str | None) -> None:
    assert kind("sales.orders", column) == expected


def test_a_name_is_a_persons_in_a_table_of_people() -> None:
    assert kind("sales.dim_customers", "name") == "name"
    assert kind("hr.people", "display_name") == "name"
    assert kind("sales.products", "name") is None
    assert kind("sales.customers", "company_name") is None


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["ann@example.com", "ben.s@example.co.uk", "c+d@mail.example.org"], "email"),
        (PHONES, "phone"),
        (CARDS, "card_number"),
        (
            [
                "GB82 WEST 1234 5698 7654 32",
                "DE89370400440532013000",
                "FR1420041010050500013M02606",
            ],
            "iban",
        ),
        (["192.0.2.1", "198.51.100.7", "2001:db8::1"], "ip_address"),
        (["123-45-6789", "219-09-9999", "078-05-1120"], "national_id"),
        (["SW1A 1AA", "M1 1AE", "CR2 6XH"], "postcode"),
        (["2025-01-01", "2025-01-02", "2025-01-03"], None),
        (["2025-01-01 10:00:00", "2025-01-02 11:30:00", "2025-01-03 12:00:00"], None),
        (["1000001", "1000002", "1000003", "1000004"], None),
        (["0000001234", "0000001235", "0000001236"], None),
        (["1.2.3", "1.2.4", "2.0.0"], None),
        (["10:15", "11:30", "12:45"], None),
        (["ORD-1", "ORD-2", "ORD-3"], None),
        ([str(4000000000000 + n) for n in range(100)], None),
    ],
)
def test_values_say_what_a_column_holds_whatever_it_is_called(values, expected) -> None:
    assert kind("sales.orders", "field_7", values) == expected


def test_two_values_alone_are_not_enough() -> None:
    assert kind("sales.orders", "field_7", ["a@example.com", "b@example.com"]) is None
    assert kind("sales.orders", "email", ["a@example.com"]) == "email"


def test_values_that_disagree_with_the_name_count() -> None:
    assert kind("sales.orders", "email", [f"template {n}" for n in range(20)]) is None
    assert kind("sales.orders", "ip", [str(n) for n in range(20)]) is None
    assert kind("sales.orders", "customer_name", [f"C-{n:04}" for n in range(20)]) is None


def test_values_that_are_hashed_or_hidden_already_are_left_alone() -> None:
    assert kind("sales.customers", "first_name", [f"{n:064x}" for n in range(20)]) is None
    assert kind("sales.customers", "email", ["[REDACTED]"] * 20) is None
    assert kind("sales.customers", "ssn", ["***"]) is None


def test_a_doubtful_column_is_a_maybe() -> None:
    mixed = ["a@example.com", "b@example.com", *(f"none {n}" for n in range(10))]
    found = look("sales.orders", "email", "varchar", mixed)
    assert found is not None and found.confidence == "maybe"
    assert look("sales.orders", "race", "varchar").confidence == "maybe"
    assert look("sales.orders", "email", "varchar").confidence == "likely"


def test_an_address_inside_a_text_or_a_record_is_found() -> None:
    notes = [f"Please write to person{n}@example.com about it." for n in range(5)]
    found = look("support.tickets", "body", "varchar", [*notes, "Thanks!"])
    assert found is not None and (found.kind, found.confidence) == ("email", "maybe")
    records = [{"contact": {"email": f"p{n}@example.com"}, "size": n} for n in range(5)]
    assert kind("support.tickets", "payload", records, "row(contact row(email varchar))") == "email"
    assert kind("sales.customers", "emails", [["a@example.com"], ["b@example.com"]]) == "email"


def test_dates_of_birth_and_types_that_hold_none() -> None:
    days = [datetime.date(1950 + n, 1, 2) for n in range(20)]
    assert kind("sales.customers", "birth_date", days, "date") == "date_of_birth"
    assert kind("sales.customers", "email", [True, False], "boolean") is None


def test_why_never_has_a_value_in_it() -> None:
    values = ["ann@example.com", "ben@example.com", "cat@example.com", "none"]
    found = look("sales.orders", "email", "varchar", values * 5)
    assert found is not None
    assert found.why == "Its name says so, and 3 of 4 different values look like email addresses."


def test_a_mask_has_the_type_of_the_column() -> None:
    assert suggested_mask("varchar(20)") == "'***'"
    assert suggested_mask("char(2)") == "CAST('***' AS char(2))"
    assert suggested_mask("timestamp(6) with time zone") == (
        "CAST(NULL AS timestamp(6) with time zone)"
    )
    assert suggested_mask("VARCHAR[]") == "CAST(NULL AS VARCHAR[])"
    assert suggested_mask("Nullable(String)") == "'***'"
    assert suggested_mask(None) == "'***'"
