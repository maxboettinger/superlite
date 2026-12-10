from slugify import slugify
from wordcount import word_count


def test_slugify_basic():
    assert slugify("Hello, World!") == "hello-world"


def test_slugify_runs_and_ends():
    assert slugify("  A  --  b__c  ") == "a-b-c"


def test_word_count_basic():
    assert word_count("a b. A") == {"a": 2, "b": 1}


def test_word_count_punctuation():
    assert word_count("Hi! hi? ho,") == {"hi": 2, "ho": 1}
