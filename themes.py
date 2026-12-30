import re

PRESETS = {
    'Fancheria': ('#0a0c10', '#d5283f'),
    'Midnight': ('#101529', '#ac99ff'),
    'Forest': ('#0a201e', '#56deb2'),
    'Ember': ('#f5f5fd', '#ff6351'),
    'Cloud': ('#ecf5ff', '#5568fe'),
}


def rgb(color):
    return tuple(bytes.fromhex(color.lstrip('#')))


def mix(a, b, amount):
    return '#' + ''.join(f'{round(x + (y - x) * amount):02x}' for x, y in zip(rgb(a), rgb(b)))


def ink(color):
    channels = [v / 255 for v in rgb(color)]
    linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in channels]
    luminance = sum(x * y for x, y in zip(linear, (.2126, .7152, .0722)))
    return '#000000' if luminance > .179 else '#ffffff'


def stylesheet(css, bg, accent):
    foreground = ink(bg)
    on_accent = ink(accent)
    light = foreground == '#000000'
    text = '#23274f' if light else '#eef0f2'
    surface = mix(bg, '#ffffff', .88) if light else mix(bg, foreground, .055)
    muted = mix(bg, foreground, .68)
    line = mix(bg, foreground, .19)
    active = accent if ink(accent) == foreground else mix(accent, foreground, .32)
    colors = {
        '#0a0c10': bg, '#eef0f2': text, '#adb1ba': muted, '#aaadb4': muted,
        '#ff8190': '#9c1436' if light else '#ff8190',
        '#171b22': surface, '#33373d': line, '#383b42': line, '#30343c': line,
        '#292e36': line, '#292d35': mix(bg, foreground, .13),
        '#81858d': muted, '#85878c': muted, '#d5283f': accent,
        '#ed344c': mix(accent, on_accent, .065), '#14181e': surface,
        '#101217': bg, '#464a51': mix(bg, foreground, .35), '#12161d': surface,
    }
    result = re.sub(r'#[0-9a-f]{6}', lambda m: colors.get(m[0], m[0]), css)
    result = result.replace('color:white', 'color:' + text)
    return result + f"""
    QPushButton#chosen, QPushButton#selected, QPushButton#red {{color:{on_accent}}}
    QPushButton#current {{border-bottom:2px solid {active}}}
    QLineEdit, QTextEdit {{selection-color:{on_accent}}}
    """
