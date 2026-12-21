"""Model definitions shared by train.py and the tests.

Only scikit-learn components are used: the pickled pipelines can be loaded by
the ml-inference-service without importing this package.
"""

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import ComplementNB
from sklearn.pipeline import FeatureUnion, Pipeline


def tfidf() -> FeatureUnion:
    # Words catch meaning ("remboursement"); character n-grams catch typos,
    # missing accents and odd spellings used by spammers ("gr@tuit").
    return FeatureUnion(
        [
            ("words", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True, strip_accents="unicode")),
            ("chars", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2, sublinear_tf=True)),
        ]
    )


def logreg_pipeline(C: float = 5.0) -> Pipeline:
    return Pipeline(
        [
            ("tfidf", tfidf()),
            ("clf", LogisticRegression(C=C, max_iter=3000, class_weight="balanced")),
        ]
    )


def naive_bayes_pipeline() -> Pipeline:
    """Comparison model for M1 (cahier des charges: 'comparée à Naive Bayes')."""
    return Pipeline([("tfidf", tfidf()), ("clf", ComplementNB())])


# What each model learns, on which rows.
TARGETS = {
    "spam": {"column": "spam_label", "ham_only": False},
    "importance": {"column": "importance", "ham_only": True},
    "category": {"column": "category", "ham_only": True},
}
