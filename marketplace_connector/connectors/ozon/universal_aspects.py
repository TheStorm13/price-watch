"""Normalize the observed Ozon storefront switcher into aspect rows."""
import re
from html import unescape
from urllib.parse import parse_qs, urljoin, urlsplit

from ...domain.errors import MarketplaceSchemaChanged
from .identity import validate_ozon_identity
from .models import MAX_VARIANTS


def _color_label(item):
    block = item.get('text')
    text = block.get('text') if isinstance(block, dict) else None
    if not isinstance(text, dict) or text.get('type') != 'tappableText':
        return ''
    tappable = text.get('tappableText')
    label = _text(tappable, 'text')
    match = re.fullmatch(r'<span[^>]*>Цвет</span>\s+([^<>]+)', unescape(label))
    return match[1].strip() if match else ''


def _text(value, key):
    field = value.get(key) if isinstance(value, dict) else None
    text = field.get('text') if isinstance(field, dict) else None
    return text.strip() if isinstance(text, str) else ''


def _variant(item, kind, current_id, base_url, color):
    common = item.get('common') if isinstance(item, dict) else None
    link = common.get('refreshDeeplink') if isinstance(common, dict) else None
    if not isinstance(link, str) or not link or re.search(r'[\s\\]', link):
        raise MarketplaceSchemaChanged('Некорректная ссылка варианта')
    url = urlsplit(urljoin(base_url, link))
    sku = re.split(r'[-/]', url.path.rstrip('/'))[-1]
    validate_ozon_identity(sku, url.geturl())
    source = parse_qs(url.query, keep_blank_values=True)
    if any(key in source and source[key] != [current_id]
           for key in ('aspect_start_sku', 'from_sku', 'originSku')):
        raise MarketplaceSchemaChanged('Ссылка варианта относится к другому товару')
    if 'size_aspect_base_sku' in source and source['size_aspect_base_sku'] != [sku]:
        raise MarketplaceSchemaChanged('Ссылка размера не совпадает с артикулом варианта')

    selected = common.get('isSelected')
    if selected is not None and type(selected) is not bool:
        raise MarketplaceSchemaChanged('Некорректный признак выбора варианта')
    # Ozon can send isSelected=false for every size, including the current SKU.
    if kind == 'imageAspect' and selected is not None and selected != (sku == current_id):
        raise MarketplaceSchemaChanged('Выбранный вариант не совпадает с артикулом')
    unavailable = common.get('isOutOfStock')
    if unavailable is not None and type(unavailable) is not bool:
        raise MarketplaceSchemaChanged('Некорректный признак наличия варианта')

    data = {}
    if kind == 'sizeAspect':
        label = _text(item, 'text')
        if not label:
            raise MarketplaceSchemaChanged('Вариант размера без подписи')
        data['searchableText'] = ' / '.join(filter(None, (label, _text(item, 'subtext'))))
    else:
        image = item.get('image')
        cover = image.get('image') if isinstance(image, dict) else None
        if isinstance(cover, str):
            parsed = urlsplit(cover)
            if parsed.scheme == 'https' and parsed.hostname:
                data['coverImage'] = cover
        if sku == current_id and color:
            data['searchableText'] = color
    return {'sku': sku, 'link': url.path, 'data': data,
            'availability': None if unavailable is None else not unavailable}


def normalize_universal_aspects(widget, current_id, base_url):
    items = widget.get('items')
    if not isinstance(items, list):
        return {}, 'Некорректный список universalAspects Ozon'

    colors = {_color_label(item) for item in items if isinstance(item, dict)}
    colors.discard('')
    color = next(iter(colors)) if len(colors) == 1 else ''
    errors = set()
    if set(widget) - {'items', 'backgroundColor', 'horizontalPadding', 'trackingInfo'}:
        errors.add('неподдерживаемая структура виджета')
    if len(colors) > 1:
        errors.add('неоднозначная подпись цвета')
    rows = []
    members = {current_id}
    for item in items:
        kind = item.get('type') if isinstance(item, dict) else None
        if kind in ('text', 'separator'):
            continue
        if kind not in ('sizeAspect', 'imageAspect'):
            errors.add('неизвестный тип элемента')
            continue
        aspect = item.get(kind)
        variants = aspect.get('variants') if isinstance(aspect, dict) else None
        if not isinstance(variants, list):
            errors.add(f'{kind}: некорректный список вариантов')
            continue
        if set(aspect) - {'variants', 'scrollType', 'moreText', 'quantitySizeLines'}:
            errors.add(f'{kind}: неподдерживаемая структура')
        more = aspect.get('moreText')
        if more is not None and (not isinstance(more, dict) or set(more) - {
            'text', 'textColor', 'textAlignment', 'typographyToken', 'trackingInfo',
        }):
            errors.add(f'{kind}: неподдерживаемое продолжение')

        row = {'aspectName': 'Размер' if kind == 'sizeAspect' else 'Цвет', 'variants': []}
        for variant in variants:
            try:
                normalized = _variant(variant, kind, current_id, base_url, color)
            except (MarketplaceSchemaChanged, ValueError) as exc:
                errors.add(f'{kind}: {exc}')
                continue
            sku = normalized['sku']
            if sku not in members and len(members) >= MAX_VARIANTS:
                errors.add(f'список превышает предел {MAX_VARIANTS} SKU')
                continue
            members.add(sku)
            row['variants'].append(normalized)
        rows.append(row)

    # The shared mapper takes a member's photo from its first aspect.
    rows.sort(key=lambda row: row['aspectName'] != 'Цвет')
    error = 'universalAspects Ozon: ' + ', '.join(sorted(errors)) if errors else None
    return {'aspects': rows}, error
