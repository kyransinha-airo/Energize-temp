"""Shared fixtures."""

from __future__ import annotations

import pytest

from energize.config import AppConfig, load_config
from energize.repository.local import LocalDocumentStore, LocalRepository
from energize.services.calendar import BusinessCalendar
from tests.helpers import FIXTURE, ROOT


@pytest.fixture
def cfg() -> AppConfig:
    return load_config(ROOT / "config")


@pytest.fixture
def calendar() -> BusinessCalendar:
    return BusinessCalendar.weekdays()


@pytest.fixture
def repo() -> LocalRepository:
    return LocalRepository(FIXTURE)


@pytest.fixture
def docs() -> LocalDocumentStore:
    return LocalDocumentStore(FIXTURE)
