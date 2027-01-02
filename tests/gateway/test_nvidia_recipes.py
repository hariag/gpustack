"""All languages must describe the same read-only guide."""

import pytest

from tokenflash.gateway.nvidia_recipes import recipes


@pytest.mark.parametrize(
    'locale,marker',
    [
        ('zh-CN', '仅供参考'),
        ('en-US', 'Reference only'),
        ('ja-JP', '参考情報'),
        ('ko_KR', '참고용'),
    ],
)
def test_consistent_guides(locale, marker):
    items = recipes(locale)
    assert len(items) == 8
    for i, j in zip(items, recipes('en'), strict=True):
        for key in ['slug', 'source', 'product', 'kind']:
            assert i[key] == j[key]
        assert len(i['steps']) == 3 and len(i['prerequisites']) == 2
        assert all(i['steps']) and all(i['prerequisites'])
        assert i['prompt'].startswith(marker)
        if locale != 'en-US':
            for k in ['title', 'steps', 'prerequisites', 'prompt', 'summary']:
                assert i[k] != j[k]
    items[0]['steps'].pop()
    assert len(recipes(locale)[0]['steps']) == 3
    assert recipes('unknown') == recipes('zh')
