"""The sweep detects missing values while retaining ordinary dataset prose."""
import pytest

from scripts.demo_text_check import broken


@pytest.mark.parametrize('text', ['undefined s', 'undefineds', 'NaN places', '$NaN', 'NaNk', '[object Object]',
                                 'Infinity m', '(null)', 'Resolution: null', 'null m', 'null'])
def test_broken_display_values(text):
    assert broken(text)


@pytest.mark.parametrize('text', ['A null hypothesis test', 'Missing and null values are excluded',
                                 'Null Island', 'A nullable column', '12 places', '0 m'])
def test_dataset_prose_is_not_a_missing_value(text):
    assert not broken(text)


@pytest.mark.parametrize('target', ['', ' ', '/undefined', 'https://example.org/null?q=x'])
def test_missing_link_targets(target):
    assert broken(target, attribute=True)


@pytest.mark.parametrize('target', ['#', '#tab-insights', 'https://example.org/null-hypothesis', '/api/layers/123'])
def test_valid_link_targets(target):
    assert not broken(target, attribute=True)
