
import pytest

from repository.git_manager import (
    normalize_github_url,
    RepositoryError
)


def test_valid_github_url():
    result = normalize_github_url(
        "https://github.com/psf/requests"
    )
    assert result == "https://github.com/psf/requests.git"


def test_url_with_git_extension():
    result = normalize_github_url(
        "https://github.com/psf/requests.git"
    )
    assert result == "https://github.com/psf/requests.git"


def test_reject_non_github_url():
    with pytest.raises(RepositoryError):
        normalize_github_url("https://example.com/project")


def test_reject_http_url():
    with pytest.raises(RepositoryError):
        normalize_github_url("http://github.com/psf/requests")


def test_reject_missing_repository():
    with pytest.raises(RepositoryError):
        normalize_github_url("https://github.com/psf")


def test_reject_extra_path():
    with pytest.raises(RepositoryError):
        normalize_github_url(
            "https://github.com/psf/requests/tree/main"
        )


def test_reject_query_string():
    with pytest.raises(RepositoryError):
        normalize_github_url(
            "https://github.com/psf/requests?tab=readme"
        )
