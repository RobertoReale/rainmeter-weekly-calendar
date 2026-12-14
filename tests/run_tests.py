"""WeeklyCalendar test suite.

Runs @Resources/Calendar.lua in a Lua 5.1 interpreter (via the `lupa` package)
against a mock of the Rainmeter API, using the synthetic feeds in tests/fixtures.

    pip install lupa
    python tests/run_tests.py

Exit code 0 means every test passed.
"""
import calendar
import os
import re
import shutil
import sys
import tempfile
import traceback
from datetime import date, datetime, timedelta, timezone

from lupa.lua51 import LuaRuntime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LUA_FILE = os.path.join(ROOT, '@Resources', 'Calendar.lua')
INI_FILE = os.path.join(ROOT, 'WeeklyCalendar.ini')
SETTINGS_FILE = os.path.join(ROOT, '@Resources', 'Settings.inc')
FIXTURES = os.path.join(ROOT, 'tests', 'fixtures')

# Gives the tests access to the script's local functions and lets them control "now".
PRELUDE = """
local _realTime = os.time
_TEST_NOW = nil
os.time = function(t)
  if t ~= nil then return _realTime(t) end
  return _TEST_NOW or _realTime()
end
"""
EXPORTS = """
_WC = { parseICS = parseICS, buildOverrides = buildOverrides, buildInstances = buildInstances,
        daysFromCivil = daysFromCivil, cfg = cfg, LANGS = LANGS, toLatin1 = toLatin1, edit = edit }
"""


def read_lua_source():
    raw = open(LUA_FILE, 'rb').read()
    if raw.startswith(b'\xff\xfe'):
        return raw[2:].decode('utf-16-le')
    return raw.decode('utf-8-sig')


def read_vars(path):
    out = {}
    for line in open(path, encoding='utf-8-sig'):
        m = re.match(r'^([A-Za-z0-9_]+)=(.*)$', line.strip())
        if m:
            out[m.group(1)] = m.group(2)
    return out


def ini_sections():
    text = open(INI_FILE, encoding='utf-8-sig').read()
    return set(re.findall(r'^\[([^\]]+)\]', text, re.M))


def ini_meters():
    """{meter: (group, hidden at load)} of WeeklyCalendar.ini (groups come from StyCal / StyMini)."""
    text = open(INI_FILE, encoding='utf-8-sig').read()
    out = {}
    for sec in re.split(r'(?m)^(?=\[)', text):
        m = re.match(r'\[([^\]]+)\]', sec)
        if not m or not re.search(r'(?m)^Meter=', sec):
            continue
        style = (re.search(r'(?m)^MeterStyle=(.*)$', sec) or re.search('()', '')).group(1) or ''
        group = 'Cal' if 'StyCal' in style else ('Mini' if 'StyMini' in style else None)
        out[m.group(1)] = (group, 'StyHidden' in style or bool(re.search(r'(?m)^Hidden=1', sec)))
    return out


# Harmless press action of every item: without one, Rainmeter drags the whole skin
NO_DRAG = '[!SetVariable WCPressed 1]'


def utc(y, mo, d, h=0, mi=0):
    return calendar.timegm((y, mo, d, h, mi, 0))


class MockSkin:
    """Minimal stand-in for Rainmeter's SKIN object: records bangs and meter state."""

    def __init__(self, variables, sections):
        self.vars = variables
        self.sections = sections
        self.options = {}
        self.visible = {}
        self.logs = []
        self.bang_count = 0
        self.bangs = []
        self.unknown = set()
        self.measure_values = {}

    def _args(self, args):
        return list(args[1:]) if args and isinstance(args[0], MockSkin) else list(args)

    def GetVariable(self, *args):
        return self.vars.get(self._args(args)[0])

    def Bang(self, *args):
        a = self._args(args)
        self.bang_count += 1
        name = a[0]
        self.bangs.append(a)
        if name in ('!SetOption', '!HideMeter', '!ShowMeter', '!UpdateMeter',
                    '!DisableMeasure', '!EnableMeasure', '!CommandMeasure'):
            if a[1] not in self.sections:
                self.unknown.add(a[1])
        if name == '!SetOption':
            self.options[(a[1], a[2])] = a[3]
        elif name == '!ShowMeter':
            self.visible[a[1]] = True
        elif name == '!HideMeter':
            self.visible[a[1]] = False
        elif name in ('!HideMeterGroup', '!ShowMeterGroup'):
            meters = [k for k, (g, _) in ini_meters().items() if g == a[1]]
            assert meters, 'no meter in the group %s' % a[1]
            for k in meters:
                self.visible[k] = name == '!ShowMeterGroup'
        elif name == '!SetVariable':
            self.vars[a[1]] = str(a[2])
        elif name == '!Log':
            self.logs.append(tuple(a[1:]))

    def GetMeasure(self, *args):
        value = self.measure_values.get(self._args(args)[0], '')

        class Measure:
            def GetStringValue(self, *a):
                return value
        return Measure()

    def opt(self, meter, option):
        return self.options.get((meter, option))

    def shown(self, meter):
        return self.visible.get(meter, False)


def new_runtime(skin):
    lua = LuaRuntime()
    lua.globals().SKIN = skin
    lua.execute(PRELUDE + read_lua_source() + EXPORTS)
    return lua


# ---------------------------------------------------------------------------
# Recurrence / timezone / parsing tests (no layout)
# ---------------------------------------------------------------------------
def load_instances(show_declined=True):
    skin = MockSkin({}, ini_sections())
    lua = new_runtime(skin)
    wc = lua.globals()._WC
    wc.cfg.lang = wc.LANGS.en
    wc.cfg.showDeclined = show_declined
    text = open(os.path.join(FIXTURES, 'sample.ics'), encoding='utf-8', newline='').read()
    wc.parseICS(text, 1)
    wc.buildOverrides()
    inst = wc.buildInstances(wc.daysFromCivil(2026, 12, 1), wc.daysFromCivil(2029, 1, 1))
    by_title = {}
    for i in range(1, len(inst) + 1):
        it = inst[i]
        by_title.setdefault(it.title, []).append(it)
    for lst in by_title.values():
        lst.sort(key=lambda it: it.s if it.kind == 'timed' else it.sDay)
    return by_title


def starts(lst):
    return [it.s for it in lst]


def test_bysetpos_last_weekday_with_builtin_zone():
    # Europe/Rome has no VTIMEZONE in the fixture: the built-in EU rule is used.
    got = starts(load_instances()['Last weekday'])
    assert got == [utc(2027, 1, 29, 8), utc(2027, 2, 26, 8), utc(2027, 3, 31, 7)], got


def test_bymonthday_and_byday_intersect():
    got = starts(load_instances()['Friday 13th'])
    assert got == [utc(2027, 8, 13, 12), utc(2028, 10, 13, 12)], got
    for t in got:
        assert datetime.fromtimestamp(t, timezone.utc).weekday() == 4  # Friday


def test_yearly_byday_without_bymonth():
    got = starts(load_instances()['Twentieth Monday'])
    assert got == [utc(2027, 5, 17, 10), utc(2028, 5, 15, 10)], got


def test_unsynced_dtstart_counts_as_first():
    got = starts(load_instances()['Unsynced start'])
    assert got == [utc(2027, 1, 6, 10), utc(2027, 1, 11, 10), utc(2027, 1, 18, 10)], got


def test_rdate_and_exdate():
    got = starts(load_instances()['Rdate and exdate'])
    assert got == [utc(2027, 2, 1, 15), utc(2027, 2, 10, 15)], got


def test_recurrence_id_override():
    inst = load_instances()
    assert starts(inst['Daily']) == [utc(2027, 3, 1, 9), utc(2027, 3, 3, 9)], starts(inst['Daily'])
    assert starts(inst['Moved']) == [utc(2027, 3, 2, 13)]


def test_us_dst_builtin_zone():
    inst = load_instances()
    assert starts(inst['New York winter']) == [utc(2027, 3, 10, 14)]
    assert starts(inst['New York summer']) == [utc(2027, 3, 15, 13)]


def test_windows_zone_name():
    assert starts(load_instances()['Windows zone']) == [utc(2027, 7, 1, 8)]


def test_vtimezone_is_used():
    assert starts(load_instances()['Custom VTIMEZONE']) == [utc(2027, 7, 1, 7)]


def test_declined_detection():
    inst = load_instances()
    assert inst['Declined meeting'][0].declined is True
    # Only the owner's PARTSTAT counts
    assert inst['Accepted meeting'][0].declined is False
    assert 'Declined meeting' not in load_instances(show_declined=False)
    assert 'Cancelled' not in inst


def test_yearly_bymonthday_applies_to_every_month():
    inst = load_instances()['First of month']
    got = [it.sDay for it in inst]
    lua_days = [(date(2027, m, 1) - date(1970, 1, 1)).days for m in (1, 2, 3)]
    assert got == lua_days, got


def test_utf8_text_and_unescape():
    assert 'Attività, università' in load_instances()


# ---------------------------------------------------------------------------
# Layout tests (full skin cycle against the mock)
# ---------------------------------------------------------------------------
class Skin:
    def __init__(self, ics='layout.ics', dir_prefix='wc_test_', feeds=None, **overrides):
        self.dir = tempfile.mkdtemp(prefix=dir_prefix)
        os.makedirs(os.path.join(self.dir, 'DownloadFile'))
        os.makedirs(os.path.join(self.dir, '@Resources'))
        shutil.copy(os.path.join(FIXTURES, ics), os.path.join(self.dir, 'DownloadFile', 'calendar1.ics'))
        # feeds: {2: 'holidays.ics', 3: 'tasks.ics'} - extra calendars, with a URL each
        for i, name in (feeds or {}).items():
            shutil.copy(os.path.join(FIXTURES, name), os.path.join(self.dir, 'DownloadFile', 'calendar%d.ics' % i))
            overrides.setdefault('IcalUrl%d' % i, 'https://example.com/feed%d.ics' % i)
        variables = read_vars(SETTINGS_FILE)
        variables.update({
            'IcalUrl1': 'https://calendar.google.com/calendar/ical/me%40example.com/private-x/basic.ics',
            'CURRENTPATH': self.dir + os.sep,
            '@': os.path.join(self.dir, '@Resources') + os.sep,
            'ClickAction': 'calendar',  # (test_click_shows_the_card checks card)
            'Language': 'en', 'StartHour': '8', 'EndHour': '20', 'AutoScroll': '1',
            'AutoScrollHour': '14', 'FirstDay': '1',
            # the wallpaper settings as before 1.19 (their own tests turn them on)
            'BgOpacity': '100', 'IdleBgOpacity': '', 'IdleOpacity': '100', 'HideEmptyHours': '0',
            # completed tasks as before 1.26 (their own tests turn the others on)
            'CompletedTasks': 'titles', 'ShowTaskList': 'hide',
        })
        variables.update({k: str(v) for k, v in overrides.items()})
        self.mock = MockSkin(variables, ini_sections())
        self.lua = new_runtime(self.mock)
        self.g = self.lua.globals()

    def at(self, y, mo, d, h, mi=0, s=0):
        self.g._TEST_NOW = self.lua.eval(
            'os.time({year=%d,month=%d,day=%d,hour=%d,min=%d,sec=%d})' % (y, mo, d, h, mi, s))

    def start(self, *now):
        self.at(*now)
        self.g.Initialize()
        self.g.Update()
        return self

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def check_clean(self):
        assert not self.mock.unknown, 'bangs to missing sections: %s' % self.mock.unknown
        errors = [l for l in self.mock.logs if l[-1] in ('Error',)]
        assert not errors, errors

    def tip(self, meter):
        """Tooltip shown while the cursor rests on meter ('' when it has none)."""
        self.g.TipOver(meter)
        text = self.mock.opt('Tip', 'ToolTipText') if self.mock.shown('Tip') else ''
        self.g.TipLeave(meter)
        return text

    def all_day(self):
        """Shown all-day chips as {text: meter index}."""
        return {self.mock.opt('ADTx%d' % i, 'Text'): i for i in range(1, 71) if self.mock.shown('ADTx%d' % i)}

    def event_titles(self):
        out = []
        for i in range(1, 81):
            if self.mock.shown('EvT%d' % i):
                out.append(self.mock.opt('EvT%d' % i, 'Text'))
        return out


def with_skin(fn):
    def run():
        sk = Skin()
        try:
            fn(sk)
            sk.check_clean()
        finally:
            sk.close()
    run.__name__ = fn.__name__
    return run


@with_skin
def test_layout_hidden_event_indicators(sk):
    sk.start(2027, 3, 3, 12)  # Wednesday 12:00, view 08-20 (week starts Monday 1 March)
    m = sk.mock
    # Tuesday (index 1): "Early run" 06:00 is above the view
    assert m.shown('HidUp1') and m.opt('HidUp1', 'Text') == '▲ 1', m.opt('HidUp1', 'Text')
    assert 'ScrollToHour(6)' in m.opt('HidUp1', 'LeftMouseUpAction')
    assert 'Early run' in sk.tip('HidUp1')
    # Wednesday (index 2): "Late dinner" 22:00-23:00 is below the view
    assert m.shown('HidDn2') and m.opt('HidDn2', 'Text') == '▼ 1'
    assert 'ScrollToHour(11)' in m.opt('HidDn2', 'LeftMouseUpAction')
    assert not m.shown('HidUp0') and not m.shown('HidDn0')
    # Clicking the indicator scrolls so the event becomes visible
    sk.g.ScrollToHour(11)
    assert not m.shown('HidDn2')
    assert 'Late dinner' in ' '.join(sk.event_titles())
    assert m.shown('HidUp1')  # Tuesday's 06:00 event is still above the 11-23 view
    assert not m.shown('HidUp2')  # Wednesday's 11:30 event is inside it


def test_small_skin_keeps_the_day_number_clear_of_the_badge():
    # A narrow column: the name and number of the day move left of "▲ n" (events above the
    # visible hours); a wide one keeps them centred
    for w, h in ((800, 440), (900, 520), (1400, 800)):
        sk = Skin(Width=w, Height=h)
        try:
            sk.start(2027, 3, 2, 12)  # Tuesday (index 1, today) has "Early run" at 06:00
            m = sk.mock
            assert m.shown('HidUp1') and m.shown('TodayCircle')
            cx = int(m.opt('DayNum1', 'X'))
            assert int(m.opt('DayName1', 'X')) == cx
            assert 'Ellipse %d,' % cx in m.opt('TodayCircle', 'Shape')
            badge = int(m.opt('HidUpBg1', 'X'))
            assert cx + 18 + 4 <= badge, (w, cx, badge)                    # the circle, then a gap
            col0 = int(m.opt('CrZone1', 'X'))                             # the column's left edge
            col1 = int(m.opt('CrZone2', 'X'))
            assert cx - 18 >= col0, (w, cx, col0)
            if w == 1400:
                assert abs(cx - (col0 + col1) / 2) <= 2, (cx, col0, col1)  # centred
            sk.check_clean()
        finally:
            sk.close()


@with_skin
def test_layout_more_all_day_tooltip(sk):
    sk.start(2027, 3, 3, 12)
    m = sk.mock
    texts = [m.opt('ADTx%d' % i, 'Text') for i in range(1, 71) if m.shown('ADTx%d' % i)]
    assert texts == ['All day 1', 'All day 2', '+3 more'], texts
    more = [i for i in range(1, 71) if m.opt('ADTx%d' % i, 'Text') == '+3 more'][0]
    assert sk.tip('ADTx%d' % more) == ('All day 3#CRLF#All day 4#CRLF#All day 5'
                                                    '#CRLF##CRLF#Click: show all#CRLF#Middle-click: open in Google Calendar')
    assert m.opt('ADTx%d' % more, 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "ExpandAllDay()"]'
    assert m.opt('ADTx%d' % more, 'MiddleMouseUpAction').startswith('["https://calendar.google.com/calendar/r/day/2027/3/4')


def ad_texts(sk):
    return [sk.mock.opt('ADTx%d' % i, 'Text') for i in range(1, 71) if sk.mock.shown('ADTx%d' % i)]


def test_all_day_rows_setting():
    sk = Skin(AllDayRows=2)
    ref = Skin()
    try:
        sk.start(2027, 3, 3, 12)
        ref.start(2027, 3, 3, 12)
        assert ad_texts(sk) == ['All day 1', '+4 more'], ad_texts(sk)
        assert int(sk.mock.opt('HL1', 'Y')) < int(ref.mock.opt('HL1', 'Y'))
        sk.check_clean()
    finally:
        sk.close()
        ref.close()


@with_skin
def test_all_day_row_expands_and_collapses(sk):
    sk.start(2027, 3, 3, 12)
    m = sk.mock
    y0 = int(m.opt('HL1', 'Y'))
    assert not m.shown('AdCollapse')
    sk.g.ExpandAllDay()
    assert ad_texts(sk) == ['All day %d' % k for k in range(1, 6)], ad_texts(sk)
    assert m.shown('AdCollapse') and m.shown('AdCollapseTxt')
    assert sk.tip('AdCollapse') == 'Show fewer'
    assert int(m.opt('HL1', 'Y')) == y0 + 2 * 22
    sk.g.CollapseAllDay()
    assert ad_texts(sk) == ['All day 1', 'All day 2', '+3 more']
    assert not m.shown('AdCollapse') and sk.tip('AdCollapse') == ''
    assert int(m.opt('HL1', 'Y')) == y0
    # Still expanded in a week without all-day items: no band, no button
    sk.g.ExpandAllDay()
    sk.g.ShiftWeek(1)
    assert ad_texts(sk) == [] and not m.shown('AdCollapse')
    assert int(m.opt('HL1', 'Y')) == 56 + 68  # gridTop right under the day headers
    sk.g.ShiftWeek(-1)
    assert len(ad_texts(sk)) == 5


def test_expanded_all_day_row_is_capped():
    sk = Skin(Height=400, AllDayRatio=0.4)
    try:
        sk.start(2027, 3, 3, 12)
        sk.g.ExpandAllDay()  # (400 - 152) * 0.4 / 22 = 4 rows
        assert ad_texts(sk) == ['All day 1', 'All day 2', 'All day 3', '+2 more'], ad_texts(sk)
        m = sk.mock
        more = [i for i in range(1, 71) if m.opt('ADTx%d' % i, 'Text') == '+2 more'][0]
        # Expanding again would not show more: the day's rows scroll. A click on "+2 more"
        # goes to the end, the wheel over the day's band moves one row, the middle click
        # opens the day
        act = m.opt('ADTx%d' % more, 'LeftMouseUpAction')
        assert act.startswith('[!CommandMeasure MeasureScript "AdScroll(') and act.endswith(', 5)"]'), act
        assert m.opt('ADBg%d' % more, 'LeftMouseUpAction') == act
        assert sk.tip('ADTx%d' % more) == ('All day 4#CRLF#All day 5#CRLF##CRLF#Click: show them - Wheel: scroll'
                                           '#CRLF#Middle-click: open in Google Calendar')
        assert m.opt('ADTx%d' % more, 'MiddleMouseUpAction').startswith('["https://calendar.google.com/')
        zones = [z for z in range(7) if m.opt('CrAdZone%d' % z, 'MouseScrollDownAction')]
        assert len(zones) == 1, zones   # only the busy day scrolls: elsewhere the wheel moves the hours
        za = 'CrAdZone%d' % zones[0]
        down, up = m.opt(za, 'MouseScrollDownAction'), m.opt(za, 'MouseScrollUpAction')
        assert down.endswith(', 1)"]') and up.endswith(', -1)"]') and down[:-6] == act[:-6], (down, up)
        bar0 = m.opt(za, 'Shape2')
        assert bar0.startswith('Rectangle ') and ',3,4,' in bar0, bar0   # thumb at the top
        run_action(sk, down)
        assert ad_texts(sk) == ['All day 2', 'All day 3', 'All day 4', 'All day 5'], ad_texts(sk)
        assert m.opt(za, 'Shape2') != bar0      # the thumb moved down
        run_action(sk, down)                    # already at the end: nothing changes
        assert ad_texts(sk) == ['All day 2', 'All day 3', 'All day 4', 'All day 5']
        run_action(sk, up)
        assert ad_texts(sk) == ['All day 1', 'All day 2', 'All day 3', '+2 more'], ad_texts(sk)
        assert m.opt(za, 'Shape2') == bar0
        run_action(sk, up)                      # already at the top
        assert ad_texts(sk) == ['All day 1', 'All day 2', 'All day 3', '+2 more']
        run_action(sk, act)
        assert ad_texts(sk) == ['All day 2', 'All day 3', 'All day 4', 'All day 5'], ad_texts(sk)
        # The rows shown are real items: a click opens them
        i5 = [i for i in range(1, 71) if m.shown('ADTx%d' % i) and m.opt('ADTx%d' % i, 'Text') == 'All day 5'][0]
        assert 'AdScroll' not in m.opt('ADBg%d' % i5, 'LeftMouseUpAction')
        assert m.opt('ADBg%d' % i5, 'LeftMouseUpAction') != ''
        # Another week and back: the place is kept; ▲ starts again from the top
        sk.g.ShiftWeek(1)
        sk.g.ShiftWeek(-1)
        assert ad_texts(sk)[-1] == 'All day 5'
        sk.g.CollapseAllDay()
        assert ad_texts(sk) == ['All day 1', 'All day 2', '+3 more'], ad_texts(sk)
        assert not m.opt(za, 'MouseScrollDownAction') and m.opt(za, 'Shape2') == ''
        sk.g.ExpandAllDay()
        assert ad_texts(sk) == ['All day 1', 'All day 2', 'All day 3', '+2 more'], ad_texts(sk)
        sk.check_clean()
    finally:
        sk.close()


@with_skin
def test_layout_declined_is_outlined(sk):
    sk.start(2027, 3, 3, 12)
    m = sk.mock
    idx = [i for i in range(1, 81) if m.opt('EvT%d' % i, 'Text') == 'Declined meeting'][0]
    shape = m.opt('EvBg%d' % idx, 'Shape')
    assert 'Fill Color 255,255,255,255' in shape and 'Stroke Color 3,155,229,255' in shape, shape
    assert 'Declined' in sk.tip('EvBg%d' % idx)
    assert 'Attività università' in sk.event_titles()


def test_layout_hide_declined():
    sk = Skin(ShowDeclined=0)
    try:
        sk.start(2027, 3, 3, 12)
        assert 'Declined meeting' not in sk.event_titles()
        sk.check_clean()
    finally:
        sk.close()


@with_skin
def test_layout_past_fade_updates_on_its_own(sk):
    sk.start(2027, 3, 3, 12)
    m = sk.mock
    idx = [i for i in range(1, 81) if (m.opt('EvT%d' % i, 'Text') or '').startswith('Ending soon')][0]
    assert 'Fill Color 3,155,229,255' in m.opt('EvBg%d' % idx, 'Shape')
    sk.at(2027, 3, 3, 12, 2)
    sk.g.Update()
    assert 'Fill Color 3,155,229,255' not in m.opt('EvBg%d' % idx, 'Shape'), m.opt('EvBg%d' % idx, 'Shape')


@with_skin
def test_layout_redundant_bangs_are_skipped(sk):
    sk.start(2027, 3, 3, 12)
    before = sk.mock.bang_count
    sk.g.ScrollHours(1)
    first = sk.mock.bang_count - before
    sk.g.ScrollHours(-1)
    before = sk.mock.bang_count
    sk.g.ResetScroll()   # same view as the one already on screen
    again = sk.mock.bang_count - before
    assert again < 10, again
    assert first < 600, first


@with_skin
def test_week_navigation_survives_week_rollover(sk):
    sk.start(2027, 3, 7, 23, 59)          # Sunday night, week of 1 March
    sk.g.ShiftWeek(1)                     # look at the week of 8 March
    assert sk.mock.opt('DayNum0', 'Text') == '8'
    sk.at(2027, 3, 8, 0, 1)               # a new week begins
    sk.g.Update()
    assert sk.mock.opt('DayNum0', 'Text') == '8', sk.mock.opt('DayNum0', 'Text')
    sk.g.ShiftWeek(-1)
    assert sk.mock.opt('DayNum0', 'Text') == '1'
    sk.g.GoToday()
    assert sk.mock.opt('DayNum0', 'Text') == '8'


def day_nums(sk):
    return [sk.mock.opt('DayNum%d' % i, 'Text') for i in range(7) if sk.mock.shown('DayNum%d' % i)]


def test_day_view():
    sk = Skin(View='day')
    try:
        sk.start(2027, 3, 3, 12)  # Wednesday
        m = sk.mock
        assert day_nums(sk) == ['3'], day_nums(sk)
        assert m.opt('DayName0', 'Text') == 'WED'
        assert m.opt('TbTitle', 'Text') == 'March 3, 2027', m.opt('TbTitle', 'Text')
        assert m.opt('TodayCircle', 'Shape').startswith('Ellipse 98,'), m.opt('TodayCircle', 'Shape')
        widths = [int(m.opt('EvBg%d' % i, 'W')) for i in range(1, 81) if m.shown('EvBg%d' % i)]
        assert widths and min(widths) > 1000, widths
        assert sk.tip('BtnPrev') == 'Previous day'
        assert m.opt('ViewSeg1', 'FontColor') == '4,30,73,255'   # selected segment
        assert m.opt('ViewSeg3', 'FontColor') == '31,31,31,255'
        assert m.shown('HidDn0') and not m.shown('HidDn1')        # "Late dinner", only today's column
        sk.g.ShiftWeek(1)                                         # the wheel moves one day
        assert day_nums(sk) == ['4'] and len(sk.all_day()) == 3
        sk.check_clean()
    finally:
        sk.close()


@with_skin
def test_three_day_view_and_switching(sk):
    sk.start(2027, 3, 3, 12)
    m = sk.mock
    assert day_nums(sk) == [str(d) for d in range(1, 8)]
    sk.g.SetView('3day')
    assert day_nums(sk) == ['3', '4', '5'], day_nums(sk)
    assert ['!WriteKeyValue', 'Variables', 'View', '3day',
            os.path.join(sk.dir, '@Resources') + os.sep + 'Private.inc'] in m.bangs
    assert m.opt('TbTitle', 'Text') == 'March 2027'
    assert sk.all_day() and m.shown('HidDn0')  # all-day row and hidden-hour badges work here too
    sk.g.ShiftView(1)
    assert day_nums(sk) == ['6', '7', '8'], day_nums(sk)
    assert m.opt('TbTitle', 'Text') == 'March 2027' and not m.shown('TodayCircle')
    # Another range shown: switching keeps its first day
    sk.g.SetView('day')
    assert day_nums(sk) == ['6']
    sk.g.GoToday()
    assert day_nums(sk) == ['3']
    sk.g.SetView('week')
    assert day_nums(sk) == [str(d) for d in range(1, 8)]
    for n in [-1] * 5 + [1] * 10:
        sk.g.ShiftView(n)
    sk.g.SetView('bogus')
    assert day_nums(sk) == [str(d) for d in range(5, 12)], day_nums(sk)  # 5 weeks on: 5-11 April


def test_view_switcher_short_labels_and_description_line():
    sk = Skin(Width=700)
    try:
        sk.start(2027, 3, 3, 12)
        assert [sk.mock.opt('ViewSeg%d' % k, 'Text') for k in (1, 2, 3)] == ['D', '3D', 'W']
        assert sk.tip('ViewHit1') == 'View: Day'
        sk.check_clean()
    finally:
        sk.close()
    ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
           "BEGIN:VEVENT\r\nUID:long\r\nDTSTART:20270303T090000\r\nDTEND:20270303T120000\r\n"
           "SUMMARY:Workshop\r\nDESCRIPTION:\\n  Bring the slides\\nand a laptop\r\nEND:VEVENT\r\n"
           "END:VCALENDAR\r\n")
    for view, expected in (('day', True), ('week', False)):
        sk = Skin(View=view)
        try:
            open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8').write(ics)
            sk.start(2027, 3, 3, 8)
            i = event_meter(sk, 'Workshop')
            detail = sk.mock.opt('EvD%d' % i, 'Text')
            assert ('Bring the slides' in detail) == expected, (view, detail)
        finally:
            sk.close()


def test_italian_translation_and_context_menu():
    sk = Skin(Language='it')
    try:
        sk.start(2027, 3, 3, 12)
        m = sk.mock
        assert m.opt('Rainmeter', 'ContextTitle') == 'Aggiorna ora'
        assert m.opt('Rainmeter', 'ContextTitle3') == 'Cerca / Vai a data...'
        assert m.opt('Rainmeter', 'ContextTitle8') == 'Indirizzi calendario'
        assert m.opt('CalAppTitle', 'Text') == 'Calendario'
        assert sk.tip('BtnPrev') == 'Settimana precedente'
        assert int(m.opt('BtnToday', 'X')) > 142  # moved right of the longer title
        sk.check_clean()
    finally:
        sk.close()


def test_dark_theme_and_color_override():
    sk = Skin(Theme='dark', NowColor='1,2,3,255')
    try:
        sk.start(2027, 3, 3, 12)
        m = sk.mock
        assert 'Fill Color 30,31,32,255' in m.opt('BG', 'Shape')
        assert m.opt('DayNum0', 'FontColor') == '227,227,227,255'
        assert '1,2,3,255' in m.opt('NowLine', 'Shape')
        sk.check_clean()
    finally:
        sk.close()


@with_skin
def test_reload_clears_only_its_own_feed_error(sk):
    sk.mock.vars['IcalUrl2'] = 'https://example.com/second.ics'
    sk.start(2027, 3, 3, 12)
    sk.g.NetError(1)
    sk.g.Reload(2)
    assert 'offline' in sk.mock.opt('TbSync', 'Text')
    sk.g.Reload(1)
    assert 'offline' not in sk.mock.opt('TbSync', 'Text')


@with_skin
def test_private_file_is_created(sk):
    sk.start(2027, 3, 3, 12)
    text = open(os.path.join(sk.dir, '@Resources', 'Private.inc'), encoding='utf-8').read()
    assert 'IcalUrl1=' in text and 'MyEmail=' in text and 'TasksToken=' in text


@with_skin
def test_many_weeks_without_errors(sk):
    sk.start(2027, 3, 3, 12)
    for n in [-1] * 10 + [1] * 25:
        sk.g.ShiftWeek(n)
    for d in [1] * 20 + [-1] * 20:
        sk.g.ScrollHours(d)


def test_tasks_and_holidays():
    sk = Skin(feeds={2: 'holidays.ics', 3: 'tasks.ics'}, Language='it')
    try:
        sk.start(2027, 3, 3, 12)  # Wednesday
        m, ad = sk.mock, sk.all_day()
        purple = '142,36,170,255'
        # Open task due today: circle, full color, after the holiday of the same day
        i = [v for k, v in ad.items() if k.startswith('○ Simulazione')][0]  # truncated to fit
        assert i > ad['Festa di prova'], ad
        assert 'Fill Color ' + purple in m.opt('ADBg%d' % i, 'Shape')
        assert m.opt('ADTx%d' % i, 'InlineSetting') == ''
        assert 'Attività' in sk.tip('ADBg%d' % i)
        # Completed task: check mark, title struck through, faded, escaped comma restored
        i = ad['✓ Esercizi, parte 2']
        assert m.opt('ADTx%d' % i, 'InlineSetting') == 'Strikethrough'
        assert m.opt('ADTx%d' % i, 'InlinePattern') == r'^\S+ (.*)$'
        assert 'Fill Color ' + purple not in m.opt('ADBg%d' % i, 'Shape')
        assert 'Attività completata' in sk.tip('ADBg%d' % i)
        # Open task on a past day: faded, not struck through
        i = ad['○ Ripasso']
        # Task notes after a blank line, one tooltip line per line of the notes
        assert sk.tip('ADBg%d' % i).endswith('#CRLF##CRLF#capitoli 1-3#CRLF#esercizi 4, 5 ( x)'
                                            '#CRLF##CRLF#Clic destro: dettagli, modifica, elimina')
        assert 'Fill Color ' + purple not in m.opt('ADBg%d' % i, 'Shape')
        assert m.opt('ADTx%d' % i, 'InlineSetting') == ''
        # Holiday: its own color
        assert 'Fill Color 11,128,67,255' in m.opt('ADBg%d' % ad['Festa di prova'], 'Shape')
        sk.check_clean()
    finally:
        sk.close()


@with_skin
def test_past_all_day_events_fade(sk):
    sk.start(2027, 3, 5, 12)  # Friday: Thursday's all-day events are over
    m = sk.mock
    i = sk.all_day()['All day 1']
    assert 'Fill Color 3,155,229,255' not in m.opt('ADBg%d' % i, 'Shape'), m.opt('ADBg%d' % i, 'Shape')
    sk.at(2027, 3, 4, 12)     # the same week seen on Thursday: not faded yet
    sk.g.GoToday()
    i = sk.all_day()['All day 1']
    assert 'Fill Color 3,155,229,255' in m.opt('ADBg%d' % i, 'Shape')


def test_unreadable_feed_is_reported():
    sk = Skin(feeds={3: 'not_ical.html'})
    try:
        sk.start(2027, 3, 3, 12)
        sk.g.Reload(3)
        m = sk.mock
        assert 'feed error' in m.opt('TbSync', 'Text'), m.opt('TbSync', 'Text')
        assert 'calendar 3' in sk.tip('TbSync')
        assert sk.event_titles(), 'the working feed must still be shown'
    finally:
        sk.close()


def test_sixth_calendar_keeps_its_color_and_tasks():
    sk = Skin(feeds={6: 'tasks.ics'})
    try:
        sk.start(2027, 3, 3, 12)
        m = sk.mock
        i = [v for k, v in sk.all_day().items() if k.startswith('○ Simulazione')][0]
        assert 'Fill Color 97,97,97,255' in m.opt('ADBg%d' % i, 'Shape'), m.opt('ADBg%d' % i, 'Shape')
        sk.g.ToggleTask(i)
        m.bangs.clear()
        m.measure_values['MeasureTaskAction'] = 'OK'
        sk.g.TaskResult()
        assert ['!CommandMeasure', 'MeasureICS6', 'Update'] in m.bangs, m.bangs
        sk.check_clean()
    finally:
        sk.close()


@with_skin
def test_empty_slots_are_disabled(sk):
    sk.start(2027, 3, 3, 12)
    for i in (2, 3, 4, 5, 6):
        assert ['!DisableMeasure', 'MeasureICS%d' % i] in sk.mock.bangs, i
    assert ['!EnableMeasure', 'MeasureICS1'] in sk.mock.bangs
    text = open(os.path.join(sk.dir, '@Resources', 'Private.inc'), encoding='utf-8').read()
    assert 'IcalUrl6=' in text


def test_unreadable_fifth_feed_is_reported():
    sk = Skin(feeds={5: 'not_ical.html'})
    try:
        sk.start(2027, 3, 3, 12)
        sk.g.Reload(5)
        assert 'feed error' in sk.mock.opt('TbSync', 'Text')
        assert 'calendar 5' in sk.tip('TbSync')
        sk.check_clean()
    finally:
        sk.close()


def test_helper_keeps_dialogs_on_top_only_when_enabled():
    # Always started (it keeps what is typed in the cards); NoZOrder.txt turns its z-order off
    for value, flag in (('1', False), ('0', True)):
        sk = Skin(KeepDialogsOnTop=value)
        try:
            folder = os.path.join(sk.dir, '@Resources', 'ZOrder')
            os.makedirs(folder)
            if not flag:
                open(os.path.join(folder, 'NoZOrder.txt'), 'w').close()   # left by KeepDialogsOnTop=0
            sk.start(2027, 3, 3, 12)
            calls = []
            sk.mock.Bang = lambda *a: calls.append(sk.mock._args(a))
            sk.g.StartHelper()
            assert ['!CommandMeasure', 'MeasureZOrderHelper', 'Run'] in calls, (value, calls)
            assert os.path.exists(os.path.join(folder, 'NoZOrder.txt')) == flag, value
        finally:
            sk.close()


def test_google_tasks_script_output():
    """Runs tools/GoogleTasksFeed.gs under Node with a fake Tasks API and parses the result."""
    node = shutil.which('node')
    if not node:
        print('      (skipped: node not installed)')
        return
    import json
    import subprocess
    script = open(os.path.join(ROOT, 'tools', 'GoogleTasksFeed.gs'), encoding='utf-8').read()
    harness = script + r"""
var calls = [];
var Utilities = { formatDate: function () { return '20270301T080000Z'; } };
var Tasks = {
  Tasklists: { list: function (a) { calls.push(['lists', a]); return { items: [{ id: 'L1', title: 'Le mie attività' }] }; } },
  Tasks: { list: function (id, a) {
    calls.push(['tasks', a]);
    if (!a.pageToken) return { nextPageToken: 'p2', items: [
      { id: 'a', title: 'Esame; parte 1, scritto', status: 'needsAction', due: '2027-03-03T00:00:00.000Z' },
      { id: 'b', title: 'Senza data', status: 'needsAction' } ] };
    return { items: [
      { id: 'c', title: 'Fatto', status: 'completed', due: '2027-03-02T00:00:00.000Z', notes: 'riga 1\nriga 2' },
      { id: 'd', title: 'Cancellato', status: 'needsAction', due: '2027-03-02T00:00:00.000Z', deleted: true } ] };
  } }
};
process.stdout.write(JSON.stringify({ ics: buildFeed(), calls: calls }));
"""
    res = subprocess.run([node, '-'], input=harness, capture_output=True, encoding='utf-8')
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert 'X-WC-TASKLIST:L1\r\nX-WC-TASKID:a\r\n' in out['ics'], out['ics']
    assert 'pageToken' not in out['calls'][1][1] and out['calls'][2][1]['pageToken'] == 'p2'
    assert out['calls'][1][1]['showHidden'] is True and out['calls'][1][1]['showCompleted'] is True
    lua = new_runtime(MockSkin({}, ini_sections()))
    wc = lua.globals()._WC
    wc.cfg.lang = wc.LANGS.en
    wc.cfg.showDeclined = True
    wc.parseICS(out['ics'], 3)
    wc.buildOverrides()
    first = wc.daysFromCivil(2027, 3, 1)
    inst = wc.buildInstances(first, first + 7)
    got = sorted((inst[i].title, inst[i].task, inst[i].sDay - first) for i in range(1, len(inst) + 1))
    assert got == [('Esame; parte 1, scritto', 'open', 2), ('Fatto', 'done', 1)], got

    # doGet(?action=complete|reopen&list=..&task=..) patches the task and answers OK
    harness = script + r"""
var patches = [];
var PropertiesService = { getScriptProperties: function () { return { getProperty: function () { return null; } }; } };
var ContentService = { MimeType: { ICAL: 'ical' }, createTextOutput: function (s) {
  return { text: s, setMimeType: function () { return this; } }; } };
var Tasks = { Tasks: { patch: function (res, list, task) {
  if (task === 'missing') throw new Error('Not Found');
  patches.push([res, list, task]); } } };
process.stdout.write(JSON.stringify({
  done: doGet({ parameter: { action: 'complete', list: 'L1', task: 'a' } }).text,
  open: doGet({ parameter: { action: 'reopen', list: 'L1', task: 'c' } }).text,
  bad: doGet({ parameter: { action: 'complete', list: 'L1', task: 'missing' } }).text,
  patches: patches }));
"""
    res = subprocess.run([node, '-'], input=harness, capture_output=True, encoding='utf-8')
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out['done'] == 'OK' and out['open'] == 'OK', out
    assert out['bad'].startswith('ERROR'), out
    assert out['patches'] == [[{'status': 'completed'}, 'L1', 'a'],
                              [{'status': 'needsAction', 'completed': None}, 'L1', 'c']], out['patches']


def test_latin1_path_conversion():
    lua = new_runtime(MockSkin({}, ini_sections()))
    # Lua decimal escapes: \195\169 is "é" in UTF-8, \233 is "é" in Latin-1
    assert lua.eval(r"_WC.toLatin1('C:\\Users\\Jos\195\169') == 'C:\\Users\\Jos\233'")
    assert lua.eval(r"_WC.toLatin1('plain') == 'plain'")
    assert lua.eval(r"_WC.toLatin1('\226\150\178') == nil")  # U+25B2 has no Latin-1 byte


def test_skin_folder_with_accented_name():
    import ctypes
    if ctypes.windll.kernel32.GetACP() != 1252:
        print('      (skipped: ANSI code page is not 1252)')
        return
    sk = Skin(dir_prefix='wc_test_José_')
    try:
        sk.start(2027, 3, 3, 12)
        # "Late dinner" is outside the view; its indicator proves the feed was read
        assert sk.mock.shown('HidDn2'), 'calendar file was not read from the accented path'
        sk.check_clean()
    finally:
        sk.close()


def test_pressing_an_item_does_not_move_the_skin():
    # Rainmeter drags the whole skin when the button is pressed where no meter has a
    # LeftMouseDownAction: every clickable meter gets one (StyItem), except the drop layer,
    # which is shown only while a task is dragged
    text = open(INI_FILE, encoding='utf-8-sig').read()
    style = re.search(r'(?ms)^\[StyItem\]\n(.*?)\n\n', text).group(1)
    assert 'LeftMouseDownAction=' in style
    bad = []
    for sec in re.split(r'(?m)^(?=\[)', text):
        m = re.match(r'\[([^\]]+)\]', sec)
        if m and re.search(r'(?m)^LeftMouseUpAction=', sec) and not m.group(1).startswith('Drag') \
                and not re.search(r'(?m)^LeftMouseDownAction=', sec) and 'StyItem' not in sec:
            bad.append(m.group(1))
    # (the toolbar title/week badge and the tile of the minimized skin are dragged like the skin)
    assert bad == ['TbTitle', 'TbWeekBg', 'TbWeek', 'MiniBg'], bad


def test_lua_file_is_utf16_with_bom():
    # Rainmeter 4.5 only treats Lua strings as UTF-8 when the script is UTF-16 LE with BOM
    assert open(LUA_FILE, 'rb').read(2) == b'\xff\xfe', 'Calendar.lua must be saved as UTF-16 LE with BOM'


@with_skin
def test_pixel_snapped_coordinates_and_sharp_grid(sk):
    sk.start(2027, 3, 3, 12)
    m = sk.mock
    # All string and shape meter positions/dimensions are integer-snapped (no fractional blur)
    for (meter, opt), val in m.options.items():
        if opt in ('X', 'Y', 'W', 'H'):
            assert re.match(r'^-?\d+$', str(val)), (meter, opt, val)
    # 1px grid lines sit on exact .5 coordinates so Direct2D renders crisp 1-pixel strokes
    for k in range(1, 20):
        key = 'Shape' if k == 1 else ('Shape%d' % k)
        s = m.opt('Grid', key) or ''
        if s.startswith('Line '):
            coords = s.split('|')[0].replace('Line ', '').strip().split(',')
            assert any(c.endswith('.5') for c in coords), (key, s)


def test_overrides_are_scoped_per_feed():
    ics1 = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        "BEGIN:VEVENT\r\nUID:shared@test\r\nDTSTART:20270301T090000Z\r\nDTEND:20270301T100000Z\r\n"
        "RRULE:FREQ=DAILY;COUNT=2\r\nSUMMARY:Feed1 Daily\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:shared@test\r\nRECURRENCE-ID:20270302T090000Z\r\n"
        "DTSTART:20270302T140000Z\r\nDTEND:20270302T150000Z\r\nSUMMARY:Feed1 Moved\r\nEND:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    ics2 = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        "BEGIN:VEVENT\r\nUID:shared@test\r\nDTSTART:20270301T090000Z\r\nDTEND:20270301T100000Z\r\n"
        "RRULE:FREQ=DAILY;COUNT=2\r\nSUMMARY:Feed2 Daily\r\nEND:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    lua = new_runtime(MockSkin({}, ini_sections()))
    wc = lua.globals()._WC
    wc.cfg.lang = wc.LANGS.en
    wc.cfg.showDeclined = True
    wc.parseICS(ics1, 1)
    wc.parseICS(ics2, 2)
    wc.buildOverrides()
    first = wc.daysFromCivil(2027, 3, 1)
    inst = wc.buildInstances(first, first + 7)
    f2 = [inst[i].s for i in range(1, len(inst) + 1) if inst[i].title == 'Feed2 Daily']
    assert f2 == [utc(2027, 3, 1, 9), utc(2027, 3, 2, 9)], f2


def test_event_conference_url_and_Empty_task():
    ics = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
        "BEGIN:VEVENT\r\nUID:u1\r\nDTSTART:20270303T100000Z\r\nDTEND:20270303T120000Z\r\n"
        "SUMMARY:Call\r\nDESCRIPTION:Join at https://meet.google.com/abc-defg-hij now\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:u2\r\nDTSTART;VALUE=DATE:20270303\r\nSUMMARY:   \r\n"
        "X-WC-TASK:COMPLETED\r\nEND:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    sk = Skin()
    try:
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8').write(ics)
        sk.start(2027, 3, 3, 12)
        m = sk.mock
        idx = [i for i in range(1, 81) if m.opt('EvT%d' % i, 'Text') == 'Call'][0]
        # Not a Google event id: the left click opens its day in Google Calendar, the middle click the link
        assert m.opt('EvBg%d' % idx, 'LeftMouseUpAction') == \
            '["https://calendar.google.com/calendar/r/day/2027/3/3?authuser=me%40example.com"]'
        assert m.opt('EvBg%d' % idx, 'MiddleMouseUpAction') == '["https://meet.google.com/abc-defg-hij"]'
        assert sk.tip('EvBg%d' % idx).endswith('#CRLF##CRLF#Middle-click: open the link#CRLF#Right-click: details, edit, delete')
        ad = sk.all_day()
        assert '✓ (no title)' in ad, ad
        sk.check_clean()
    finally:
        sk.close()


GOOGLE_ICS = (
    "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
    "BEGIN:VEVENT\r\nUID:abc123@google.com\r\nDTSTART:20270303T100000Z\r\nDTEND:20270303T110000Z\r\n"
    "SUMMARY:Lezione\r\n"
    "DESCRIPTION:<b>Aula</b> 3.0.3<br>Portare il <a href=\"https://example.com/x\">libro</a> &amp; appunti"
    "\\n\\n-::~:~::~:~:~:~:~:~::~:~::-\\nJoin with Google Meet: https://meet.google.com/abc-defg-hij"
    "\\nPlease do not edit this section.\\n-::~:~::~:~:~:~:~:~::~:~::-\r\n"
    "END:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:rec@google.com\r\nDTSTART:20270301T090000Z\r\nDTEND:20270301T093000Z\r\n"
    "RRULE:FREQ=DAILY;COUNT=5\r\nSUMMARY:Daily\r\nEND:VEVENT\r\n"
    "END:VCALENDAR\r\n"
)


def google_skin(**overrides):
    sk = Skin(**overrides)
    open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8').write(GOOGLE_ICS)
    sk.start(2027, 3, 3, 8)
    return sk


def event_meter(sk, title):
    return [i for i in range(1, 81) if sk.mock.shown('EvT%d' % i)
            and sk.mock.opt('EvT%d' % i, 'Text').startswith(title)][0]


def eid_link(event_id, cal='me@example.com'):
    import base64
    from urllib.parse import quote
    eid = base64.b64encode(('%s %s' % (event_id, cal)).encode()).decode().rstrip('=')
    return 'https://calendar.google.com/calendar/event?eid=%s&authuser=me%%40example.com' % quote(eid, safe='')


def test_event_description_tooltip_is_cleaned():
    sk = google_skin()
    try:
        tip = sk.tip('EvBg%d' % event_meter(sk, 'Lezione'))
        # HTML turned into lines, entities decoded, Google Meet block left out
        assert tip.startswith('Lezione#CRLF#'), tip
        assert '#CRLF##CRLF#Aula 3.0.3#CRLF#Portare il libro & appunti' in tip, tip
        assert 'Meet' not in tip and '::' not in tip and '<' not in tip, tip
        sk.check_clean()
    finally:
        sk.close()


def test_double_quotes_preserved_in_titles_descriptions_and_escaped_in_urls():
    sk = create_skin()
    try:
        m, g = sk.mock, sk.g
        add_event(sk, 1,
                  'BEGIN:VEVENT\nUID:q1@google.com\n'
                  'DTSTART:%s\nDTEND:%s\n'
                  'SUMMARY:Comprare "Animals 50"\n'
                  'DESCRIPTION:<p>Edizione &quot;Sandstone&quot; &amp; &quot;LP&quot;</p>\n'
                  'URL:https://example.com/?q="pink"\n'
                  'END:VEVENT\n' % (utc_of_local(2027, 3, 3, 14, compact=True),
                                    utc_of_local(2027, 3, 3, 15, compact=True)))
        g.Reload(1)
        i = event_meter(sk, 'Comprare "Animals 50"')
        tip = sk.tip('EvBg%d' % i)
        assert tip.startswith('Comprare "Animals 50"#CRLF#'), tip
        assert 'Edizione "Sandstone" & "LP"' in tip, tip
        texts = open_card(sk, 'EvBg%d' % i)
        assert any('Comprare "Animals 50"' in t for t in texts), texts
        assert any('Edizione "Sandstone" & "LP"' in t for t in texts), texts
        # Single-string action bang in openAct() escapes " as %22 so quoting cannot break
        open_link_el = card_el(sk, 'Open link')
        assert m.opt(open_link_el, 'LeftMouseUpAction').startswith('["https://example.com/?q=%22pink%22"]'), \
            m.opt(open_link_el, 'LeftMouseUpAction')
        # Editing keeps real double quotes in DefaultValue (does not corrupt them into single quotes)
        g.ItemEdit()
        assert m.opt('MeasureCreateInput', 'DefaultValue') == 'Comprare "Animals 50"'
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()


def test_click_opens_event_in_google_calendar():
    sk = google_skin()
    try:
        m = sk.mock
        i = event_meter(sk, 'Lezione')
        assert m.opt('EvBg%d' % i, 'LeftMouseUpAction') == '["%s"]' % eid_link('abc123')
        assert m.opt('EvT%d' % i, 'LeftMouseUpAction') == '["%s"]' % eid_link('abc123')
        # The Meet link found in the description: middle click
        assert m.opt('EvBg%d' % i, 'MiddleMouseUpAction') == '["https://meet.google.com/abc-defg-hij"]'
        # Occurrence of a recurring event: "<id>_<original start in UTC>"
        i = event_meter(sk, 'Daily')
        assert m.opt('EvBg%d' % i, 'LeftMouseUpAction') == '["%s"]' % eid_link('rec_20270301T090000Z')
        assert m.opt('EvBg%d' % i, 'MiddleMouseUpAction') == ''
        sk.check_clean()
    finally:
        sk.close()
    sk = google_skin(ClickAction='link')
    try:
        m = sk.mock
        i = event_meter(sk, 'Lezione')
        assert m.opt('EvBg%d' % i, 'LeftMouseUpAction') == '["https://meet.google.com/abc-defg-hij"]'
        assert m.opt('EvBg%d' % i, 'MiddleMouseUpAction') == '["%s"]' % eid_link('abc123')
        assert 'Middle-click: open in Google Calendar' in sk.tip('EvBg%d' % i)
        # Without a link the left click still opens Google Calendar
        i = event_meter(sk, 'Daily')
        assert m.opt('EvBg%d' % i, 'LeftMouseUpAction') == '["%s"]' % eid_link('rec_20270301T090000Z')
    finally:
        sk.close()


def test_click_shows_the_card():
    # ClickAction=card: a left click shows the details (as the right click); the middle
    # click opens Google Calendar, or the link of an event without one
    sk = google_skin(ClickAction='card')
    try:
        m, g = sk.mock, sk.g
        i = event_meter(sk, 'Lezione')
        for meter in ('EvBg%d' % i, 'EvT%d' % i):
            assert m.opt(meter, 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "ItemCard(\'ev\', %d)"]' % i
        assert m.opt('EvBg%d' % i, 'MiddleMouseUpAction') == '["%s"]' % eid_link('abc123')
        assert sk.tip('EvBg%d' % i).endswith('Middle-click: open in Google Calendar#CRLF#Click: details, edit, delete')
        run_action(sk, m.opt('EvBg%d' % i, 'LeftMouseUpAction'))
        assert m.shown('CrCard') and any(t.startswith('Lezione') for t in card_texts(sk)), card_texts(sk)
        assert 'Open in Google' in card_texts(sk) and 'Open link' in card_texts(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()
    # All-day chips and the lines of the month view; tasks too
    sk = Skin(feeds={3: 'tasks.ics'}, ClickAction='card', DragToMove='0')
    try:
        sk.start(2027, 3, 3, 12)
        m, g = sk.mock, sk.g
        i = [v for k, v in sk.all_day().items() if k.startswith('○ Simulazione')][0]
        assert m.opt('ADBg%d' % i, 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "ItemCard(\'ad\', %d)"]' % i
        run_action(sk, m.opt('ADBg%d' % i, 'LeftMouseUpAction'))
        assert m.shown('CrCard') and 'Simulazione Tema di Esame' in card_texts(sk), card_texts(sk)
        g.CardClose()
        g.SetView('month')
        lines = [k for k in range(1, 400) if 'MLn%d' % k in m.sections and m.shown('MLn%d' % k)
                 and 'Simulazione' in (m.opt('MLn%d' % k, 'Text') or '')]
        assert lines, 'no month line'
        act = m.opt('MLn%d' % lines[0], 'LeftMouseUpAction')
        assert act == '[!CommandMeasure MeasureScript "ItemCard(\'ml\', %d)"]' % lines[0], act
        run_action(sk, act)
        assert m.shown('CrCard') and 'Simulazione Tema di Esame' in card_texts(sk), card_texts(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()


def test_task_check_button():
    sk = Skin(feeds={3: 'tasks.ics'})
    try:
        sk.start(2027, 3, 3, 12)
        m = sk.mock
        ad = sk.all_day()
        i = [v for k, v in ad.items() if k.startswith('○ Simulazione')][0]
        # The chip is pressed to drag it (a click opens the task's day through DragDrop),
        # the circle checks it
        assert m.opt('ADBg%d' % i, 'LeftMouseDownAction') == '[!CommandMeasure MeasureScript "DragStart(%d)"]' % i
        assert m.opt('ADChk%d' % i, 'LeftMouseDownAction') == NO_DRAG
        assert m.shown('ADChk%d' % i) and sk.tip('ADChk%d' % i) == 'Mark complete'
        assert m.opt('ADChk%d' % i, 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "ToggleTask(%d)"]' % i
        assert 'Ellipse' in m.opt('ADChk%d' % i, 'MouseOverAction')
        # Tasks from an older script (no list id): the button says to update the script
        old = ad['○ Ripasso']
        assert 'GoogleTasksFeed.gs' in sk.tip('ADChk%d' % old)
        m.bangs.clear()
        sk.g.ToggleTask(old)
        assert ['!CommandMeasure', 'MeasureTaskAction', 'Run'] not in m.bangs
        assert 'update the Tasks script' in m.opt('TbSync', 'Text'), m.opt('TbSync', 'Text')

        m.bangs.clear()
        sk.g.ToggleTask(i)
        assert ['!SetOption', 'MeasureTaskAction', 'Parameter',
                '-s -f -L -m 30 https://example.com/feed3.ics?action=complete&list=L1&task=t-open'] in m.bangs, m.bangs
        assert ['!CommandMeasure', 'MeasureTaskAction', 'Run'] in m.bangs
        # Shown as completed at once
        i = [v for k, v in sk.all_day().items() if k.startswith('✓ Simulazione')][0]
        assert m.opt('ADTx%d' % i, 'InlineSetting') == 'Strikethrough'
        assert sk.tip('ADChk%d' % i) == 'Mark uncompleted'

        # Google confirms: the tasks feed is downloaded again
        m.bangs.clear()
        m.measure_values['MeasureTaskAction'] = 'OK'
        sk.g.TaskResult()
        assert ['!CommandMeasure', 'MeasureICS3', 'Update'] in m.bangs, m.bangs
        feed = os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics')
        text = open(feed, encoding='utf-8', newline='').read()
        open(feed, 'w', encoding='utf-8', newline='').write(text.replace('NEEDS-ACTION', 'COMPLETED', 1))
        sk.g.Reload(3)
        assert any(k.startswith('✓ Simulazione') for k in sk.all_day())

        # A change Google does not confirm is undone; an old script answers with the feed
        i = [v for k, v in sk.all_day().items() if k.startswith('✓ Simulazione')][0]
        sk.g.ToggleTask(i)
        assert any(k.startswith('○ Simulazione') for k in sk.all_day())
        m.measure_values['MeasureTaskAction'] = 'BEGIN:VCALENDAR'
        sk.g.TaskResult()
        assert any(k.startswith('✓ Simulazione') for k in sk.all_day()), sk.all_day()
        assert 'update the Tasks script' in m.opt('TbSync', 'Text'), m.opt('TbSync', 'Text')
        sk.g.ToggleTask(i)
        m.measure_values['MeasureTaskAction'] = ''  # no answer (curl failed)
        sk.g.TaskResult()
        assert 'task not saved' in m.opt('TbSync', 'Text'), m.opt('TbSync', 'Text')

        # Script authorized for reading only: say how to allow editing, with Google's reason
        sk.g.ToggleTask(i)
        m.measure_values['MeasureTaskAction'] = (
            "ERROR Non disponi dell'autorizzazione necessaria per chiamare tasks.tasks.patch. "
            "Autorizzazioni obbligatorie: https://www.googleapis.com/auth/tasks.\n")
        sk.g.TaskResult()
        assert any(k.startswith('✓ Simulazione') for k in sk.all_day()), sk.all_day()
        assert m.opt('TbSync', 'Text').endswith('allow editing tasks'), m.opt('TbSync', 'Text')
        tip = sk.tip('TbSync')
        assert 'run the function authorize' in tip and 'Google: Non disponi' in tip, tip
        # A confirmed change clears the notice
        sk.g.ToggleTask(i)
        m.measure_values['MeasureTaskAction'] = 'OK'
        sk.g.TaskResult()
        assert 'allow editing' not in m.opt('TbSync', 'Text'), m.opt('TbSync', 'Text')
        sk.check_clean()
    finally:
        sk.close()


# ---------------------------------------------------------------------------
# Dragging a task to another day
# ---------------------------------------------------------------------------
DAY_W = (1400 - 64 - 14) / 7          # Width in Settings.inc, time gutter and right margin
DAY_LINK = '["https://calendar.google.com/calendar/r/day/2027/3/3?authuser=me%40example.com"]'
DRAG_METERS = ['DragArea', 'DragHi', 'DragPrev', 'DragPrevTx'] + ['DragZone%d' % i for i in range(7)]


def task_chip(sk, prefix='○ Simulazione'):
    return [v for k, v in sk.all_day().items() if k.startswith(prefix)][0]


def chip_col(sk, i):
    return int((int(sk.mock.opt('ADBg%d' % i, 'X')) - 64) // DAY_W)


def task_params(sk):
    return [b[3] for b in sk.mock.bangs if b[:3] == ['!SetOption', 'MeasureTaskAction', 'Parameter']]


def drag_skin(**kw):
    sk = Skin(feeds={3: 'tasks.ics'}, **kw)
    sk.start(2027, 3, 3, 12)  # Wednesday: the open task is in column 2
    return sk


def test_drag_chip_actions():
    sk = drag_skin()
    try:
        m = sk.mock
        i = task_chip(sk)
        for meter in ('ADBg%d' % i, 'ADTx%d' % i):
            assert m.opt(meter, 'LeftMouseDownAction') == '[!CommandMeasure MeasureScript "DragStart(%d)"]' % i
            assert m.opt(meter, 'LeftMouseUpAction') == '' and m.opt(meter, 'MouseActionCursorName') == 'SizeAll'
        assert sk.tip('ADBg%d' % i).endswith('#CRLF##CRLF#Right-click: details, edit, delete#CRLF#Drag: move it to another day')
        # Not draggable: tasks of an older script (no ids) and events
        for title in ('○ Ripasso', 'All day 1'):
            j = sk.all_day()[title]
            assert m.opt('ADBg%d' % j, 'LeftMouseDownAction') == NO_DRAG, title
            assert m.opt('ADBg%d' % j, 'LeftMouseUpAction') != '' and m.opt('ADBg%d' % j, 'MouseActionCursorName') == 'Hand'
        assert not any(m.shown(d) for d in DRAG_METERS)
        # The drop layer is placed by the layout: one zone per column, from the header to the grid bottom
        assert [m.opt('DragZone%d' % c, 'X') for c in range(7)] == [str(int(64 + c * DAY_W + 0.5)) for c in range(7)]
        assert m.opt('DragZone0', 'Y') == '56' and m.opt('DragZone0', 'H') == str(int(m.vars['Height']) - 28 - 56)
        sk.check_clean()
    finally:
        sk.close()
    # The day view has nowhere to drag to
    sk = drag_skin(View='day')
    try:
        assert sk.mock.opt('ADBg%d' % task_chip(sk), 'LeftMouseDownAction') == NO_DRAG
        assert sk.mock.opt('ADBg%d' % task_chip(sk), 'LeftMouseUpAction') == DAY_LINK
    finally:
        sk.close()


def test_drag_click_shows_the_card():
    # ClickAction=card: a click on an item that can be dragged shows its card too
    sk = drag_skin(ClickAction='card')
    try:
        m, g = sk.mock, sk.g
        i = task_chip(sk)
        g.DragStart(i)
        g.DragOver(2)
        g.DragDrop(2)
        assert m.shown('CrCard') and 'Simulazione Tema di Esame' in card_texts(sk), card_texts(sk)
        assert not task_params(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()
    sk = edit_skin(ClickAction='card')
    try:
        m, g = sk.mock, sk.g
        i = event_meter(sk, 'Lezione')
        start = slot_of(sk, clock_of(utc(2027, 3, 3, 10)))
        g.DragEvent(i, 10)
        g.DragSlot(start)
        g.DragSlotDrop(start)
        assert m.shown('CrCard') and card_texts(sk)[0] == 'Lezione', card_texts(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()


def test_drag_click_opens_the_day():
    sk = drag_skin()
    try:
        m = sk.mock
        i = task_chip(sk)
        sk.g.DragStart(i)
        assert m.shown('DragArea') and all(m.shown('DragZone%d' % c) for c in range(7))
        m.bangs.clear()
        sk.g.DragOver(2)          # the zones appear under the cursor: its own column
        sk.g.DragDrop(2)
        assert [DAY_LINK] in m.bangs, m.bangs
        assert not task_params(sk) and not any(m.shown(d) for d in DRAG_METERS)
        sk.check_clean()
    finally:
        sk.close()


def test_drag_moves_the_task():
    sk = drag_skin()
    try:
        m = sk.mock
        i = task_chip(sk)
        assert chip_col(sk, i) == 2
        friday = [j for j in sk.all_day().values() if chip_col(sk, j) == 4]
        purple = '142,36,170'
        sk.g.DragStart(i)
        sk.g.DragOver(2)
        sk.g.DragOver(4)
        # Friday's column is highlighted and the task previewed in its first free row
        assert m.shown('DragHi') and m.opt('DragHi', 'X') == str(int(64 + 4 * DAY_W + 0.5) + 2)
        assert 'Fill Color %s,28' % purple in m.opt('DragHi', 'Shape')
        assert m.shown('DragPrev') and m.opt('DragPrev', 'Y') == str(56 + 68 + 3 + len(friday) * 22)
        assert m.opt('DragPrevTx', 'Text').startswith('○ Simulazione')
        assert m.opt('TbSync', 'Text') == 'Move to Fri 5'
        assert purple not in m.opt('ADBg%d' % i, 'Shape')   # the source chip fades
        m.bangs.clear()
        sk.g.DragDrop(4)
        assert task_params(sk) == ['-s -f -L -m 30 https://example.com/feed3.ics'
                                   '?action=move&list=L1&task=t-open&due=2027-03-05'], task_params(sk)
        assert ['!CommandMeasure', 'MeasureTaskAction', 'Run'] in m.bangs
        # Shown on Friday at once, in its own color again
        i = task_chip(sk)
        assert chip_col(sk, i) == 4 and purple in m.opt('ADBg%d' % i, 'Shape')
        assert not any(m.shown(d) for d in DRAG_METERS)
        assert 'Move to' not in m.opt('TbSync', 'Text')
        # Google confirms: the feed is downloaded again, and it has the new date
        m.bangs.clear()
        m.measure_values['MeasureTaskAction'] = 'OK'
        sk.g.TaskResult()
        assert ['!CommandMeasure', 'MeasureICS3', 'Update'] in m.bangs
        feed = os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics')
        text = open(feed, encoding='utf-8', newline='').read()
        open(feed, 'w', encoding='utf-8', newline='').write(text.replace('20270303', '20270305', 1))
        sk.g.Reload(3)
        assert chip_col(sk, task_chip(sk)) == 4

        # Script authorized for reading only: the task goes back
        sk.g.DragStart(task_chip(sk))
        sk.g.DragOver(1)
        sk.g.DragDrop(1)
        assert chip_col(sk, task_chip(sk)) == 1
        m.measure_values['MeasureTaskAction'] = 'ERROR Missing scope https://www.googleapis.com/auth/tasks'
        sk.g.TaskResult()
        assert chip_col(sk, task_chip(sk)) == 4
        assert m.opt('TbSync', 'Text').endswith('allow editing tasks'), m.opt('TbSync', 'Text')
        sk.check_clean()
    finally:
        sk.close()


def test_drag_then_complete_before_the_answer():
    sk = drag_skin()
    try:
        m = sk.mock
        sk.g.DragStart(task_chip(sk))
        sk.g.DragOver(4)
        sk.g.DragDrop(4)
        sk.g.ToggleTask(task_chip(sk))               # sent after the move
        i = task_chip(sk, '✓ Simulazione')
        assert chip_col(sk, i) == 4
        m.bangs.clear()
        m.measure_values['MeasureTaskAction'] = 'ERROR Backend Error'
        sk.g.TaskResult()                            # the move failed: the completion stays
        i = task_chip(sk, '✓ Simulazione')
        assert chip_col(sk, i) == 2, chip_col(sk, i)
        assert task_params(sk)[-1].endswith('action=complete&list=L1&task=t-open'), task_params(sk)
        m.measure_values['MeasureTaskAction'] = 'OK'
        sk.g.TaskResult()
        assert chip_col(sk, task_chip(sk, '✓ Simulazione')) == 2
        sk.check_clean()
    finally:
        sk.close()


def test_drag_cancel():
    sk = drag_skin()
    try:
        m = sk.mock
        i = task_chip(sk)
        shape, sync = m.opt('ADBg%d' % i, 'Shape'), m.opt('TbSync', 'Text')
        for cancel in ('right click', 'back home', 'timeout'):
            sk.g.DragStart(i)
            sk.g.DragOver(4)
            if cancel == 'right click':
                sk.g.DragCancel(1)                   # the left button is still down
                assert m.shown('DragArea') and not m.shown('DragZone2') and not m.shown('DragHi')
                sk.g.DragCancel()                    # its release, over DragArea
            elif cancel == 'back home':
                sk.g.DragOver(2)
                assert not m.shown('DragHi') and m.opt('TbSync', 'Text') == sync
                sk.g.DragDrop(2)
            else:
                sk.g.ScrollHours(1)                  # no layout while dragging
                assert m.shown('DragHi') and m.opt('ADBg%d' % i, 'Shape') != shape
                sk.at(2027, 3, 3, 12, 0, 25)
                sk.g.Update()
                sk.at(2027, 3, 3, 12)
            assert not any(m.shown(d) for d in DRAG_METERS), cancel
            assert m.opt('ADBg%d' % i, 'Shape') == shape and m.opt('TbSync', 'Text') == sync, cancel
            assert not task_params(sk) and task_chip(sk) == i, cancel
        sk.g.DragCancel()                            # the cursor leaves the skin: nothing to do
        sk.g.DragOver(3)
        sk.g.DragDrop(3)
        assert not task_params(sk) and not m.shown('DragHi')
        sk.check_clean()
    finally:
        sk.close()


def test_google_tasks_script_birthdays():
    node = shutil.which('node')
    if not node:
        print('      (skipped: node not installed)')
        return
    import json
    import subprocess
    script = open(os.path.join(ROOT, 'tools', 'GoogleTasksFeed.gs'), encoding='utf-8').read()
    harness = script + r"""
var calls = [];
var Utilities = { formatDate: function () { return '20270301T080000Z'; } };
var ContentService = { MimeType: { ICAL: 'ical' }, createTextOutput: function (s) {
  return { text: s, setMimeType: function () { return this; } }; } };
var Tasks = { Tasklists: { list: function () { return { items: [] }; } } };
var Calendar = { Events: { list: function (cal, a) {
  calls.push([cal, a]);
  if (!a.pageToken) return { nextPageToken: 'p2', items: [
    { id: 'b1', summary: "Marco's birthday", start: { date: '1997-03-04' }, end: { date: '1997-03-05' },
      recurrence: ['RRULE:FREQ=YEARLY'],
      htmlLink: 'https://www.google.com/calendar/event?eid=YjE' },
    { id: 'b2', summary: 'Gone', status: 'cancelled', start: { date: '2027-03-05' } } ] };
  return { items: [
    { id: 'b3', summary: 'Leap', start: { date: '2000-02-29' }, end: { date: '2000-03-01' },
      recurrence: ['RRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1', 'BAD:ignored'] },
    { id: 'b1_20270304', recurringEventId: 'b1', originalStartTime: { date: '2027-03-04' },
      summary: "Marco's birthday (party)", start: { date: '2027-03-06' }, end: { date: '2027-03-07' } },
    { id: 'b4', summary: 'Anna', start: { date: '2027-06-01' } } ] };
} } };
var withCal = doGet({ parameter: { feed: 'birthdays' } }).text;
var tasks = doGet({ parameter: {} }).text;
var failing = (Calendar.Events.list = function () { throw new Error('Not allowed'); }, buildBirthdays());
Calendar = undefined;
var noService = buildBirthdays();
process.stdout.write(JSON.stringify({ ics: withCal, tasks: tasks, calls: calls, failing: failing, noService: noService }));
"""
    res = subprocess.run([node, '-'], input=harness, capture_output=True, encoding='utf-8')
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    ics = out['ics']
    assert 'X-WR-CALNAME:Birthdays\r\n' in ics and 'X-WR-CALNAME:Google Tasks' in out['tasks']
    assert ('BEGIN:VEVENT\r\nUID:b1@birthdays.google.com\r\nDTSTAMP:20270301T080000Z\r\n'
            'DTSTART;VALUE=DATE:19970304\r\nDTEND;VALUE=DATE:19970305\r\n'
            'RRULE:FREQ=YEARLY\r\n'
            "SUMMARY:Marco's birthday\r\nURL:https://www.google.com/calendar/event?eid=YjE\r\nEND:VEVENT\r\n") in ics, ics
    assert ('UID:b3@birthdays.google.com\r\nDTSTAMP:20270301T080000Z\r\n'
            'DTSTART;VALUE=DATE:20000229\r\nDTEND;VALUE=DATE:20000301\r\n'
            'RRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1\r\nSUMMARY:Leap\r\n') in ics, ics
    assert 'BAD:ignored' not in ics
    assert ('UID:b1@birthdays.google.com\r\nDTSTAMP:20270301T080000Z\r\n'
            'DTSTART;VALUE=DATE:20270306\r\nDTEND;VALUE=DATE:20270307\r\n'
            'RECURRENCE-ID;VALUE=DATE:20270304\r\n'
            "SUMMARY:Marco's birthday (party)\r\n") in ics, ics
    assert 'Gone' not in ics and 'UID:b4@birthdays.google.com\r\nDTSTAMP:20270301T080000Z\r\nDTSTART;VALUE=DATE:20270601\r\nSUMMARY:Anna\r\n' in ics
    first = out['calls'][0]
    assert (first[0] == 'primary' and first[1]['eventTypes'] == ['birthday']
            and first[1]['singleEvents'] is False and first[1]['showDeleted'] is False
            and 'timeMin' not in first[1] and 'timeMax' not in first[1]), first
    assert out['calls'][1][1]['pageToken'] == 'p2'
    assert out['failing'] == 'ERROR Not allowed' and out['noService'].startswith('ERROR add the Google Calendar API')


def test_birthdays_feed_in_the_skin():
    bday_url = SCRIPT_URL + '?feed=birthdays'
    sk = Skin(IcalUrl1=bday_url, IcalUrl3=SCRIPT_URL, feeds={3: 'tasks.ics'})
    try:
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(
            'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nX-WR-CALNAME:Birthdays\r\n'
            'BEGIN:VEVENT\r\nUID:b1@birthdays.google.com\r\nDTSTART;VALUE=DATE:19970304\r\nDTEND;VALUE=DATE:19970305\r\n'
            'RRULE:FREQ=YEARLY\r\n'
            "SUMMARY:Marco's birthday\r\nURL:https://www.google.com/calendar/event?eid=YjE\r\nEND:VEVENT\r\n"
            'BEGIN:VEVENT\r\nUID:b2@birthdays.google.com\r\nDTSTART;VALUE=DATE:20000229\r\nDTEND;VALUE=DATE:20000301\r\n'
            'RRULE:FREQ=YEARLY;BYMONTH=2;BYMONTHDAY=-1\r\n'
            "SUMMARY:Leap birthday\r\nEND:VEVENT\r\n"
            'END:VCALENDAR\r\n')
        sk.start(2027, 3, 3, 12)
        m, g = sk.mock, sk.g
        assert g._WC.cfg.scriptFeed == 3                     # not the birthdays address
        i = sk.all_day()["Marco's birthday"]
        assert chip_col(sk, i) == 3
        assert m.opt('ADBg%d' % i, 'LeftMouseUpAction') == '["https://www.google.com/calendar/event?eid=YjE"]'
        texts = open_card(sk, 'ADBg%d' % i)
        assert 'Delete' not in texts and 'Edit' not in texts
        assert any('Birthdays come from Google Contacts' in t for t in texts), texts
        g.CardClose()
        # Annual birthdays show in past and future years beyond any 60-day window (and Feb 29 falls on Feb 28)
        sk.at(2025, 3, 4, 12); g.GoToday()
        assert "Marco's birthday" in sk.all_day()
        sk.at(2026, 2, 28, 12); g.GoToday()
        assert "Leap birthday" in sk.all_day()
        sk.at(2028, 2, 29, 12); g.GoToday()
        assert "Leap birthday" in sk.all_day()
        # The script says what is missing
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(
            'ERROR add the Google Calendar API service to the Tasks script (README, "Birthdays")')
        g.Reload(1)
        assert 'Calendar 1: ERROR add the Google Calendar API service' in sk.tip('TbSync'), sk.tip('TbSync')
        sk.check_clean()
    finally:
        sk.close()


def test_google_tasks_script_move():
    node = shutil.which('node')
    if not node:
        print('      (skipped: node not installed)')
        return
    import json
    import subprocess
    script = open(os.path.join(ROOT, 'tools', 'GoogleTasksFeed.gs'), encoding='utf-8').read()
    harness = script + r"""
var patches = [];
var PropertiesService = { getScriptProperties: function () { return { getProperty: function () { return null; } }; } };
var ContentService = { MimeType: { ICAL: 'ical' }, createTextOutput: function (s) {
  return { text: s, setMimeType: function () { return this; } }; } };
var Tasks = { Tasks: { patch: function (res, list, task) {
  if (task === 'missing') throw new Error('Not Found');
  patches.push([res, list, task]); } } };
function move(p) { p.action = 'move'; return doGet({ parameter: p }).text; }
process.stdout.write(JSON.stringify({
  ok: move({ list: 'L1', task: 'a', due: '2027-03-05' }),
  badDate: move({ list: 'L1', task: 'a', due: '5/3/2027' }),
  noDate: move({ list: 'L1', task: 'a' }),
  noTask: move({ list: 'L1', due: '2027-03-05' }),
  missing: move({ list: 'L1', task: 'missing', due: '2027-03-05' }),
  patches: patches }));
"""
    res = subprocess.run([node, '-'], input=harness, capture_output=True, encoding='utf-8')
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out['ok'] == 'OK', out
    assert out['badDate'] == 'ERROR bad date' and out['noDate'] == 'ERROR bad date', out
    assert out['noTask'].startswith('ERROR') and out['missing'] == 'ERROR Not Found', out
    assert out['patches'] == [[{'due': '2027-03-05T00:00:00.000Z'}, 'L1', 'a']], out['patches']


# ---------------------------------------------------------------------------
# Month view
# ---------------------------------------------------------------------------
def epoch_day(y, mo, d):
    return (date(y, mo, d) - date(1970, 1, 1)).days


def month_lines(sk):
    """Shown month lines as [(cell number, text, meter)]."""
    m, out = sk.mock, []
    boxes = [(c, int(m.opt('MHit%d' % c, 'X')), int(m.opt('MHit%d' % c, 'Y')),
              int(m.opt('MHit%d' % c, 'W')), int(m.opt('MHit%d' % c, 'H')))
             for c in range(1, 43) if m.shown('MHit%d' % c)]
    for i in range(1, 211):
        if m.shown('MLn%d' % i):
            x, y = int(m.opt('MLn%d' % i, 'X')), int(m.opt('MLn%d' % i, 'Y'))
            cell = [c for c, bx, by, bw, bh in boxes if bx <= x < bx + bw and by <= y < by + bh]
            out.append((cell[0], m.opt('MLn%d' % i, 'Text'), 'MLn%d' % i))
    return out


def cells_shown(sk):
    return [c for c in range(1, 43) if sk.mock.shown('MHit%d' % c)]


def test_month_view_grid():
    sk = Skin(View='month', feeds={3: 'tasks.ics'})
    try:
        sk.start(2027, 3, 3, 12)  # March 2027 starts on a Monday: 5 weeks
        m = sk.mock
        assert cells_shown(sk) == list(range(1, 36)), cells_shown(sk)
        assert m.opt('TbTitle', 'Text') == 'March 2027' and not m.shown('TbWeek')
        assert m.opt('ViewSeg4', 'Text') == 'Month' and m.opt('ViewSeg4', 'FontColor') == '4,30,73,255'
        assert sk.tip('BtnNext') == 'Next month'
        assert [m.opt('DayName%d' % c, 'Text') for c in range(7)] == ['MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT', 'SUN']
        # Today: white number on the blue circle; the next month's days are muted
        assert m.opt('MNum3', 'Text') == '3' and m.opt('MNum3', 'FontColor') == '255,255,255,255'
        assert m.opt('TodayCircle', 'Shape').startswith('Ellipse %s,%s,12' % (m.opt('MNum3', 'X'), m.opt('MNum3', 'Y')))
        assert m.shown('TodayCircle')
        assert m.opt('MNum1', 'Text') == '1 Mar' and m.opt('MNum2', 'FontColor') == '31,31,31,255'
        assert m.opt('MNum32', 'Text') == '1 Apr' and m.opt('MNum32', 'FontColor') == '116,119,117,255'
        # A day opens in the day view; the middle click opens it in Google Calendar
        mar4 = epoch_day(2027, 3, 4)
        assert m.opt('MHit4', 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "SetView(\'day\', %d)"]' % mar4
        assert m.opt('MNum4', 'MiddleMouseUpAction').startswith('["https://calendar.google.com/calendar/r/day/2027/3/4')
        assert sk.tip('MHit4').startswith('March 4, 2027#CRLF#Click: open this day')
        # Only the month's meters: the week view's are hidden, the now line too
        for meter in ('EvBg1', 'ADBg1', 'HL1', 'TzLabel', 'DayNum0', 'BtnUpHour', 'NowLine', 'HidDn2'):
            assert not m.shown(meter), meter
        # Tasks: same chip as in the week view, struck through when completed
        lines = month_lines(sk)
        done = [l for l in lines if l[1].startswith('✓ Esercizi')][0]
        assert done[0] == 2 and m.opt(done[2], 'InlineSetting') == 'Strikethrough'
        task = [l for l in lines if l[1].startswith('○ Simulazione')][0]
        assert task[0] == 3 and m.opt(task[2], 'InlineSetting') == ''
        # The wheel and the arrows change the month: February 2027 has 4 weeks, August 6
        sk.g.ScrollHours(-1)
        assert m.opt('TbTitle', 'Text') == 'February 2027' and cells_shown(sk) == list(range(1, 29))
        assert not m.shown('MLn%d' % (len(month_lines(sk)) + 1))
        for _ in range(6):
            sk.g.ShiftView(1)
        assert m.opt('TbTitle', 'Text') == 'August 2027' and cells_shown(sk) == list(range(1, 43))
        assert m.opt('MNum1', 'Text') == '26' and m.opt('MNum7', 'Text') == '1 Aug'
        assert not m.shown('TodayCircle')
        sk.g.GoToday()
        assert m.opt('TbTitle', 'Text') == 'March 2027'
        # December -> January of the next year
        for _ in range(10):
            sk.g.ShiftView(1)
        assert m.opt('TbTitle', 'Text') == 'January 2028', m.opt('TbTitle', 'Text')
        sk.check_clean()
    finally:
        sk.close()


def test_month_view_more_and_items():
    sk = Skin(View='month', Height=500)  # small cells: two lines each
    try:
        sk.start(2027, 3, 3, 12)
        m = sk.mock
        thu = [l for l in month_lines(sk) if l[0] == 4]
        assert len(thu) == 2 and thu[0][1] == 'All day 1' and thu[1][1].startswith('+'), thu
        more = thu[1][2]
        mar4 = epoch_day(2027, 3, 4)
        assert m.opt(more, 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "SetView(\'day\', %d)"]' % mar4
        tip = sk.tip(more)
        assert tip.startswith('All day 2#CRLF#All day 3'), tip
        assert tip.endswith('Click: open this day#CRLF#Middle-click: open in Google Calendar'), tip
        assert m.opt(more, 'FontColor') == '116,119,117,255'
        # From the month to that day
        sk.g.SetView('day', mar4)
        assert day_nums(sk) == ['4'] and not m.shown('MHit1') and not m.shown('MLn1')
        sk.check_clean()
    finally:
        sk.close()


def test_month_view_lines_match_the_week_view():
    sk = google_skin()
    try:
        m = sk.mock
        i = event_meter(sk, 'Lezione')
        week_tip, week_act = sk.tip('EvBg%d' % i), m.opt('EvBg%d' % i, 'LeftMouseUpAction')
        sk.g.SetView('month')
        assert ['!WriteKeyValue', 'Variables', 'View', 'month',
                os.path.join(sk.dir, '@Resources') + os.sep + 'Private.inc'] in m.bangs
        line = [l for l in month_lines(sk) if l[1].endswith('Lezione')][0]
        assert line[0] == 3 and re.match(r'^\d\d:\d\d Lezione$', line[1]), line
        assert sk.tip(line[2]) == week_tip
        assert m.opt(line[2], 'LeftMouseUpAction') == week_act
        assert m.opt(line[2], 'Padding') == '14,0,4,0'   # after the dot
        # The daily event: one line per day, with its feed's color in the dot (faded once over)
        daily = [l for l in month_lines(sk) if l[1].endswith('Daily')]
        assert [l[0] for l in daily] == [1, 2, 3, 4, 5], daily
        shp = m.opt('MShp4', 'Shape')
        assert shp.startswith('Ellipse 10,') and '3,155,229,255' in shp, shp
        assert '3,155,229,255' not in m.opt('MShp1', 'Shape')
        # Back to the week: the month's meters are hidden again
        sk.g.SetView('week')
        assert not any(m.shown('MLn%d' % k) for k in range(1, 211)) and not m.shown('MHit1')
        assert m.shown('TzLabel') and event_meter(sk, 'Lezione')
        sk.check_clean()
    finally:
        sk.close()


def test_month_view_drag_a_task():
    sk = Skin(View='month', feeds={3: 'tasks.ics'})
    try:
        sk.start(2027, 3, 3, 12)
        m, g = sk.mock, sk.g
        purple = '142,36,170'

        def task_line():
            return [l for l in month_lines(sk) if l[1].startswith('○ Simulazione')][0]

        def shapes(meter):
            return {k: v for (mt, k), v in m.options.items() if mt == meter and k.startswith('Shape')}

        cell, _, ln = task_line()
        k = int(ln[3:])
        assert cell == 3
        assert m.opt(ln, 'LeftMouseDownAction') == '[!CommandMeasure MeasureScript "DragStart(%d)"]' % k
        assert m.opt(ln, 'LeftMouseUpAction') == '' and m.opt(ln, 'MouseActionCursorName') == 'SizeAll'
        assert sk.tip(ln).endswith('#CRLF##CRLF#Right-click: details, edit, delete#CRLF#Drag: move it to another day'), sk.tip(ln)
        # Not draggable: a task of an older script (no ids), an event, "+N more"
        other = [l for l in month_lines(sk) if l[1].startswith('○ Ripasso')][0][2]
        assert m.opt(other, 'LeftMouseDownAction') == NO_DRAG and m.opt(other, 'LeftMouseUpAction') != ''
        assert m.opt(other, 'MouseActionCursorName') == 'Hand'
        # One drop zone per cell
        for c in (0, 4, 34):
            assert [m.opt('DragZone%d' % c, o) for o in 'XYWH'] == [m.opt('MHit%d' % (c + 1), o) for o in 'XYWH']

        # A click: the zones appear, the release on its own cell opens the day
        g.DragStart(k)
        assert all(m.shown('DragZone%d' % c) for c in range(35)) and not m.shown('DragZone35')
        m.bangs.clear()
        g.DragOver(2)
        g.DragDrop(2)
        assert [DAY_LINK] in m.bangs and not task_params(sk)
        assert not any(m.shown('DragZone%d' % c) for c in range(42)) and not m.shown('DragArea')

        # To Friday 5: the cell is highlighted, the task previewed after its all-day items
        before = shapes('MShp3')
        fri_allday = [l for l in month_lines(sk) if l[0] == 5 and not re.match(r'^\d\d:\d\d ', l[1])]
        g.DragStart(k)
        g.DragOver(2)
        g.DragOver(4)
        x5, y5 = int(m.opt('MHit5', 'X')), int(m.opt('MHit5', 'Y'))
        assert m.shown('DragHi') and m.opt('DragHi', 'X') == str(x5 + 2) and m.opt('DragHi', 'Y') == str(y5 + 2)
        assert 'Fill Color %s,28' % purple in m.opt('DragHi', 'Shape')
        assert m.opt('DragPrev', 'Y') == str(y5 + 26 + len(fri_allday) * 18) and m.opt('DragPrev', 'H') == '16'
        assert m.opt('DragPrevTx', 'Text').startswith('○ Simulazione')
        assert m.opt('TbSync', 'Text') == 'Move to Fri 5'
        changed = [o for o, v in shapes('MShp3').items() if v != before[o]]
        assert len(changed) == 1 and purple not in shapes('MShp3')[changed[0]], changed   # faded
        g.DragDrop(4)
        assert task_params(sk) == ['-s -f -L -m 30 https://example.com/feed3.ics'
                                   '?action=move&list=L1&task=t-open&due=2027-03-05'], task_params(sk)
        assert task_line()[0] == 5 and not m.shown('DragHi')
        assert 'Move to' not in m.opt('TbSync', 'Text')

        # The wheel changes the month only after the drop; a right click cancels
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        k = int(task_line()[2][3:])
        g.DragStart(k)
        g.DragOver(10)
        g.ScrollHours(1)
        assert m.opt('TbTitle', 'Text') == 'March 2027' and m.shown('DragHi')
        g.DragCancel(1)
        g.DragCancel()
        assert m.opt('TbTitle', 'Text') == 'April 2027' and not m.shown('DragHi')
        sk.check_clean()
    finally:
        sk.close()


def test_month_view_pixel_snapping_and_dark_theme():
    sk = Skin(View='month', Theme='dark', feeds={2: 'holidays.ics', 3: 'tasks.ics'})
    try:
        sk.start(2027, 3, 3, 12)
        m = sk.mock
        for (meter, opt), val in m.options.items():
            if opt in ('X', 'Y', 'W', 'H'):
                assert re.match(r'^-?\d+$', str(val)), (meter, opt, val)
        for k in range(1, 12):
            s = m.opt('Grid', 'Shape' if k == 1 else 'Shape%d' % k)
            assert s.startswith('Line ') and '.5' in s, (k, s)
        assert m.opt('MNum10', 'FontColor') == '227,227,227,255'
        sk.check_clean()
    finally:
        sk.close()


def test_one_tooltip_carrier():
    sk = Skin(View='month', feeds={3: 'tasks.ics'})
    try:
        sk.start(2027, 3, 3, 12)
        m, g = sk.mock, sk.g
        # No meter has a tooltip of its own: Rainmeter would create a window for each
        assert [k for k in m.options if k[1] == 'ToolTipText' and k[0] != 'Tip'] == []
        assert not m.shown('Tip')
        task = [l for l in month_lines(sk) if l[1].startswith('○ Simulazione')][0][2]
        # Entering the cell, then a line in it: the line (on top) wins, whatever the order
        g.TipOver('MHit3')
        assert m.shown('Tip') and m.opt('Tip', 'ToolTipText').startswith('March 3, 2027')
        assert m.opt('Tip', 'X') == m.opt('MHit3', 'X') and m.opt('Tip', 'W') == m.opt('MHit3', 'W')
        g.TipOver(task)
        assert m.opt('Tip', 'ToolTipText').startswith('○ Simulazione Tema di Esame#CRLF#Task')
        assert m.opt('Tip', 'H') == '16' and m.opt('Tip', 'Y') == str(int(m.opt(task, 'Y')) - 8)
        g.TipLeave('MHit3'); g.TipOver('MHit3')
        assert m.opt('Tip', 'ToolTipText').startswith('○ Simulazione')
        # Back on the cell background, then out of the skin
        g.TipLeave(task)
        assert m.opt('Tip', 'ToolTipText').startswith('March 3, 2027')
        g.TipLeave('MHit3')
        assert not m.shown('Tip')
        # A layout under a resting cursor: the carrier follows, or hides when the item is gone
        g.TipOver(task)
        g.SetView('week')
        assert not m.shown('Tip')
        i = task_chip(sk)
        g.TipOver('ADTx%d' % i)
        assert m.opt('Tip', 'ToolTipText').startswith('○ Simulazione')
        g.TipOver('ADChk%d' % i)
        assert m.opt('Tip', 'ToolTipText') == 'Mark complete'
        assert "TipLeave('ADChk%d')" % i in m.opt('ADChk%d' % i, 'MouseLeaveAction')
        g.TipLeave('ADChk%d' % i)
        g.ShiftView(1)                             # the chip's slot now holds another item
        assert not m.shown('Tip') or not m.opt('Tip', 'ToolTipText').startswith('○ Simulazione')
        sk.check_clean()
    finally:
        sk.close()


# ---------------------------------------------------------------------------
# Creating items (cards)
# ---------------------------------------------------------------------------
SCRIPT_URL = 'https://script.google.com/macros/s/TEST/exec'
HOLIDAY_URL = ('https://calendar.google.com/calendar/ical/it.italian%23holiday%40group.v.calendar.google.com'
               '/public/basic.ics')
CARD_METERS = ['CrCard', 'CrDismiss', 'CrDraft', 'CrDraftTx'] + ['CrTx%d' % k for k in range(1, 61)]


def ini_order():
    text = open(INI_FILE, encoding='utf-8-sig').read()
    return re.findall(r'^\[([^\]]+)\]', text, re.M)


def card_texts(sk):
    return [sk.mock.opt('CrTx%d' % k, 'Text') for k in range(1, 61) if sk.mock.shown('CrTx%d' % k)]


def card_el(sk, text):
    """The card meter showing text."""
    return [m for m in ('CrTx%d' % k for k in range(1, 61))
            if sk.mock.shown(m) and sk.mock.opt(m, 'Text') == text][0]


def run_action(sk, action):
    """Runs the [!CommandMeasure MeasureScript "..."] bangs of a mouse action."""
    calls = re.findall(r'!CommandMeasure MeasureScript "([^"]*)"', action or '')
    assert calls, action
    for lua in calls:
        sk.lua.execute(lua)


def press(sk):
    """The press of a click on the skin: the plugin closes the open box (its OnDismissAction)."""
    b = sk.lua.eval('_WC.edit.box')
    if b:
        run_action(sk, sk.mock.opt(b.m, 'OnDismissAction'))


def enc(s):
    from urllib.parse import quote
    return quote(s, safe='')


def utc_of_local(y, mo, d, h, mi=0, compact=False):
    """UTC time of a local time (the time zone of this computer, as Calendar.lua uses)."""
    import time
    t = datetime.fromtimestamp(time.mktime((y, mo, d, h, mi, 0, 0, 0, -1)), timezone.utc)
    return t.strftime('%Y%m%dT%H%M%SZ' if compact else '%Y-%m-%dT%H:%M:%SZ')


def clock_of(epoch):
    return datetime.fromtimestamp(epoch).strftime('%H:%M')


def create_skin(script=True, **kw):
    if script:
        kw.setdefault('IcalUrl3', SCRIPT_URL)
    sk = Skin(feeds={3: 'tasks.ics'}, **kw)
    sk.start(2027, 3, 3, 12)  # Wednesday; 08:00-20:00 visible
    return sk


def hour_y(sk):
    """Y of the hour labels: {'10:00': y}."""
    m = sk.mock
    return {m.opt('HL%d' % k, 'Text'): int(m.opt('HL%d' % k, 'Y')) for k in range(1, 26) if m.shown('HL%d' % k)}


def zone_y(sk, col, clock):
    """$MouseY$ in CrZone<col> of a time like '10:20'."""
    h, mi = (int(x) for x in clock.split(':'))
    ys = hour_y(sk)
    y0, y1 = ys['%02d:00' % h], ys['%02d:00' % (h + 1)]
    # one pixel lower: a label rounded up would fall in the half hour before
    return round(y0 + (y1 - y0) * mi / 60) + 1 - int(sk.mock.opt('CrZone%d' % col, 'Y'))


def add_event(sk, feed, vevent):
    path = os.path.join(sk.dir, 'DownloadFile', 'calendar%d.ics' % feed)
    text = open(path, encoding='utf-8', newline='').read()
    nl = '\r\n' if '\r\n' in text else '\n'
    text = text.replace('END:VCALENDAR', vevent.replace('\n', nl) + 'END:VCALENDAR')
    open(path, 'w', encoding='utf-8', newline='').write(text)


def test_create_event_card_and_draft():
    sk = create_skin()
    try:
        m, g = sk.mock, sk.g
        hl = hour_y(sk)
        m.bangs.clear()
        g.CreateAt(2, zone_y(sk, 2, '10:20'))          # Wednesday 10:20: an event 10:00-11:00
        assert all(m.shown(x) for x in ('CrCard', 'CrDismiss', 'CrDraft', 'CrDraftTx'))
        top, h = int(m.opt('CrDraft', 'Y')), int(m.opt('CrDraft', 'H'))
        assert abs(top - hl['10:00']) <= 1 and abs(top + h - hl['11:00']) <= 2, (top, h, hl)
        assert int(m.opt('CrZone2', 'X')) <= int(m.opt('CrDraft', 'X')) < int(m.opt('CrZone3', 'X'))
        assert m.opt('CrDraftTx', 'Text') == '(no title)#CRLF#10:00 – 11:00', m.opt('CrDraftTx', 'Text')
        texts = card_texts(sk)
        for t in ('Event', 'Task', 'Wed 3 Mar', '10:00', '11:00', 'All day', 'me@example.com', 'Save', 'More options'):
            assert t in texts, (t, texts)
        assert m.opt(card_el(sk, 'Event'), 'FontColor') == '4,30,73,255'      # selected
        # Save is always a button (a click on it closes the box: see test_text_typed_before_a_click)
        assert m.opt(card_el(sk, 'Save'), 'FontColor') == '255,255,255,255'
        assert m.opt(card_el(sk, 'Save'), 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "CreateSave()"]'
        # The title box opens over the title field, inside the card, right of the column
        assert ['!CommandMeasure', 'MeasureCreateInput', 'ExecuteBatch 1'] in m.bangs
        cx, cy, cw, ch = (int(m.opt('CrCard', o)) for o in 'XYWH')
        ix, iy = int(m.opt('MeasureCreateInput', 'X')), int(m.opt('MeasureCreateInput', 'Y'))
        assert cx < ix < cx + cw and cy < iy < cy + ch, (cx, cy, cw, ch, ix, iy)
        assert cx + 12 == int(m.opt('CrZone3', 'X')) + 8
        assert m.opt('MeasureCreateInput', 'SolidColor') == '255,255,255,255'
        assert 'Press Enter to save' in texts
        # Esc or a click elsewhere closes the box: the field shows the placeholder again
        g.CreateInputClosed()
        assert 'Add title' in card_texts(sk) and 'Press Enter to save' not in card_texts(sk)
        run_action(sk, m.opt(card_el(sk, 'Add title'), 'LeftMouseUpAction'))   # click: type again
        assert m.bangs.count(['!CommandMeasure', 'MeasureCreateInput', 'ExecuteBatch 1']) == 2

        # The wheel: the start moves the event, the end stays 15 min after the start
        start = card_el(sk, '10:00')
        assert m.opt(start, 'MouseScrollUpAction') == '[!CommandMeasure MeasureScript "CreateAdjust(\'start\', 1)"]'
        assert sk.tip(start) == 'Click: type - Wheel: change'
        assert sk.tip(card_el(sk, 'Wed 3 Mar')) == 'Click: pick date - Right-click: type - Wheel: change'
        g.CreateAdjust('start', 1)
        assert '10:15' in card_texts(sk) and '11:15' in card_texts(sk)
        for _ in range(8):
            g.CreateAdjust('end', -1)
        assert '10:15' in card_texts(sk) and '10:30' in card_texts(sk), card_texts(sk)
        g.CreateAdjust('date', 1)
        assert 'Thu 4 Mar' in card_texts(sk)
        assert int(m.opt('CrZone3', 'X')) <= int(m.opt('CrDraft', 'X')) < int(m.opt('CrZone4', 'X'))
        # Task: date only, the list, no "More options"; a task draft in the all-day row
        g.CreateType('task')
        texts = card_texts(sk)
        assert 'My Tasks' in texts and '10:15' not in texts and 'More options' not in texts and 'All day' not in texts
        assert int(m.opt('CrDraft', 'H')) == 20 and m.opt('CrDraftTx', 'Text') == '○ (no title)'
        g.CreateType('event')
        g.CreateToggleAllDay()
        assert '10:15' not in card_texts(sk) and int(m.opt('CrDraft', 'H')) == 20
        sk.check_clean()

        # Closing hides every meter of the card and clears their actions
        g.CardClose()
        assert not any(m.shown(x) for x in CARD_METERS)
        assert all(m.opt('CrTx%d' % k, 'LeftMouseUpAction') in (None, '') for k in range(1, 21))

        # Sunday: the card goes left of the column; at the bottom it stays inside the skin
        g.CreateAt(6, int(m.opt('CrZone6', 'H')) - 3)
        cx, cy, cw, ch = (int(m.opt('CrCard', o)) for o in 'XYWH')
        assert cx + cw - 12 <= int(m.opt('CrZone6', 'X')) - 8 + 1, (cx, cw)
        assert cy + ch - 12 <= int(m.vars['Height']) - 8
        g.CardClose()
        # The toolbar "+": today at the next half hour
        assert sk.tip('CrNew') == 'Create'
        assert '[CrNew]' in open(INI_FILE, encoding='utf-8').read()
        g.TipOver('CrNew')
        g.CreateNew()                                  # LeftMouseUpAction of [CrNew]
        assert not m.shown('Tip')                      # the button's tooltip goes under the card
        assert '12:00' in card_texts(sk) and '13:00' in card_texts(sk) and 'Wed 3 Mar' in card_texts(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()


def test_text_typed_before_a_click():
    # The helper of @Resources/ZOrder copies the text of the open box into Typed.txt (the skin
    # creates the file when it opens a box): a click on Save or on another part of the card
    # closes the box without Enter, and the text stays.
    sk = create_skin()
    try:
        m, g = sk.mock, sk.g
        typed = os.path.join(sk.dir, '@Resources', 'ZOrder', 'Typed.txt')

        def helper(text):
            assert os.path.exists(typed)               # a box is open
            open(typed, 'w', encoding='utf-8', newline='').write('WC\n' + text)

        # Without the helper (no folder): Save with no title opens the box again
        g.CreateAt(2, zone_y(sk, 2, '10:20'))
        g.CreateInputClosed()
        assert 'Add title' in card_texts(sk)
        m.bangs.clear()
        run_action(sk, m.opt(card_el(sk, 'Save'), 'LeftMouseUpAction'))
        assert ['!CommandMeasure', 'MeasureCreateInput', 'ExecuteBatch 1'] in m.bangs and not task_params(sk)
        g.CreateInputClosed()
        g.CardClose()

        # With it: typed, then a click on Save
        os.makedirs(os.path.dirname(typed))
        g.CreateAt(2, zone_y(sk, 2, '10:20'))
        assert open(typed, encoding='utf-8').read() == 'END'     # the cursor after the text
        helper('prova "uno" #2')
        g.CreateInputClosed()                          # the click closes the box first
        assert not os.path.exists(typed)
        run_action(sk, m.opt(card_el(sk, 'Save'), 'LeftMouseUpAction'))
        assert task_params(sk)[-1].startswith('-s -f -L -m 30 ' + SCRIPT_URL + '?action=createevent&cal=&title='
                                              + enc('prova "uno" #2') + '&start='), task_params(sk)[-1]
        assert not m.shown('CrCard')
        m.measure_values['MeasureTaskAction'] = 'OK abc1@google.com'
        g.TaskResult()

        # A click on Task keeps the title; the box opens again with it
        g.CreateAt(3, zone_y(sk, 3, '10:20'))
        helper('Comprare il latte')
        g.CreateInputClosed()
        g.CreateType('task')
        assert m.opt('MeasureCreateInput', 'DefaultValue') == 'Comprare il latte'
        assert m.opt('CrDraftTx', 'Text') == '○ Comprare il latte'
        # the time box too: typed, then a click on Save
        g.CreateType('event')
        g.CreateInputClosed()
        run_action(sk, m.opt(card_el(sk, '10:00'), 'LeftMouseUpAction'))
        assert open(typed, encoding='utf-8').read() == ''         # a time: the plugin selects it
        helper('11:30')
        g.TimeInputClosed()
        assert '11:30' in card_texts(sk) and '12:30' in card_texts(sk), card_texts(sk)
        # Enter still saves; a later box starts empty again (no text of the one before)
        g.CardTitle()
        helper('Comprare il latte e il pane')
        m.vars['CreateTitle'] = 'Comprare il latte e il pane'
        g.CreateSubmit()
        assert task_params(sk)[-1].startswith('-s -f -L -m 30 ' + SCRIPT_URL + '?action=createevent&cal=&title='
                                              + enc('Comprare il latte e il pane') + '&start='
                                              + enc(utc_of_local(2027, 3, 4, 11, 30))), task_params(sk)[-1]
        assert not os.path.exists(typed)
        # Esc without changes (the helper copied the text as shown) or with nothing copied
        g.CreateAt(2, zone_y(sk, 2, '16:20'))
        g.CreateInputClosed()
        assert 'Add title' in card_texts(sk)
        g.CardTitle()
        helper('')
        g.CreateInputClosed()
        assert 'Add title' in card_texts(sk)
        g.CardClose()
        # A quick tap on Save, handled before the box closes: the text typed so far
        m.measure_values['MeasureTaskAction'] = 'OK abc2@google.com'
        g.TaskResult()
        g.CreateAt(4, zone_y(sk, 4, '09:20'))
        helper('Tap veloce')
        run_action(sk, m.opt(card_el(sk, 'Save'), 'LeftMouseUpAction'))
        assert task_params(sk)[-1].startswith('-s -f -L -m 30 ' + SCRIPT_URL + '?action=createevent&cal=&title=Tap%20veloce&start=')
        g.CreateInputClosed()                          # the close, later: nothing more
        assert not m.shown('CrCard') and not os.path.exists(typed)
        sk.check_clean()
    finally:
        sk.close()

    # The edit form: a new title typed, then Save; an emptied title keeps the old one
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        typed = os.path.join(sk.dir, '@Resources', 'ZOrder', 'Typed.txt')
        os.makedirs(os.path.dirname(typed))
        open_card(sk, 'ADBg%d' % task_chip(sk))
        g.ItemEdit()
        open(typed, 'w', encoding='utf-8', newline='').write('WC\n')
        g.CreateInputClosed()
        assert 'Simulazione Tema di Esame' in card_texts(sk)
        g.CardTitle()
        open(typed, 'w', encoding='utf-8', newline='').write('WC\nSimulazione 2')
        g.CreateInputClosed()
        run_action(sk, m.opt(card_el(sk, 'Save'), 'LeftMouseUpAction'))
        assert task_params(sk)[-1].endswith('?action=edittask&list=L1&task=t-open&title=Simulazione%202'), task_params(sk)[-1]
        sk.check_clean()
    finally:
        sk.close()


def test_quick_clicks_keep_what_was_typed():
    # The plugin closes the open box on the press of a click but tells the skin up to 44 ms
    # later: a quick click (a touchpad tap) is handled first. What was typed stays in its own
    # field, the close of that box changes nothing more, and the box the click asked for opens
    # once the plugin has closed the one before (CardBoxes, a moment after the close).
    sk = Skin(feeds={3: 'tasks_v2.ics'}, IcalUrl3=SCRIPT_URL)
    sk.start(2027, 3, 3, 12)
    try:
        m, g = sk.mock, sk.g
        typed = os.path.join(sk.dir, '@Resources', 'ZOrder', 'Typed.txt')
        os.makedirs(os.path.dirname(typed))
        batch = ['!CommandMeasure', 'MeasureCreateInput', 'ExecuteBatch 1']
        later = '[!Delay 50][!CommandMeasure MeasureScript "CardBoxes()"]'

        def helper(text):
            assert os.path.exists(typed)               # a box is open
            open(typed, 'w', encoding='utf-8', newline='').write('WC\n' + text)

        def box():
            b = g._WC.edit.box
            return b and (b.m, b.n, b.field, bool(b.taken))

        def close(measure='MeasureCreateInput'):
            run_action(sk, m.opt(measure, 'OnDismissAction'))

        def click(text):
            run_action(sk, m.opt(card_el(sk, text), 'LeftMouseUpAction'))

        # Typed, then a quick click on Task: the title stays, the box opens again after the close
        g.CreateAt(2, zone_y(sk, 2, '10:20'))
        assert box() == ('MeasureCreateInput', 1, 'title', False)
        assert m.opt('MeasureCreateInput', 'OnDismissAction') == '[!CommandMeasure MeasureScript "CreateInputClosed(1)"]'
        assert m.opt('MeasureCreateInput', 'Command1') == \
            '[!SetVariable CreateTitle """$UserInput$"""][!CommandMeasure MeasureScript "CreateSubmit(1)"]'
        helper('Comprare il latte')
        m.bangs.clear()
        click('Task')
        assert m.opt('CrDraftTx', 'Text') == '○ Comprare il latte' and 'Comprare il latte' in card_texts(sk)
        assert batch not in m.bangs and box() == ('MeasureCreateInput', 1, 'title', True)
        assert ['[!Delay 700][!CommandMeasure MeasureScript "CardBoxes(1)"]'] in m.bangs
        close()                                        # the close of box 1, later
        assert box() is None and batch not in m.bangs and [later] in m.bangs
        assert m.opt('CrDraftTx', 'Text') == '○ Comprare il latte'
        g.CardBoxes()
        assert batch in m.bangs and box() == ('MeasureCreateInput', 2, 'title', False)
        assert m.opt('MeasureCreateInput', 'DefaultValue') == 'Comprare il latte'
        assert open(typed, encoding='utf-8').read() == 'END'
        g.CardBoxes(1)                                 # the fallback for box 1: nothing more
        assert box() == ('MeasureCreateInput', 2, 'title', False)
        # changed, then back to Event with a quick click: the new title in the box
        helper('Comprare il latte e il pane')
        click('Event')
        close()
        g.CardBoxes()
        assert m.opt('MeasureCreateInput', 'DefaultValue') == 'Comprare il latte e il pane'
        assert g._WC.edit.card.title == 'Comprare il latte e il pane' and g._WC.edit.card.type == 'event'
        # and a slow click (the close first) still keeps it
        close()
        click('Task')
        assert m.opt('MeasureCreateInput', 'DefaultValue') == 'Comprare il latte e il pane'
        assert box() == ('MeasureCreateInput', 4, 'title', False)

        # A quick click on Add details: the title stays the title, the details box opens empty
        helper('Titolo X')
        click('Add details')
        close()
        assert g._WC.edit.card.notes == '' and g._WC.edit.card.title == 'Titolo X'
        g.CardBoxes()
        assert box() == ('MeasureCreateInput', 5, 'notes', False)
        assert m.opt('MeasureCreateInput', 'DefaultValue') == '' and m.opt('MeasureCreateInput', 'FontSize') == '9'
        helper('una nota')
        m.vars['CreateTitle'] = 'una nota'
        close_cmd = m.opt('MeasureCreateInput', 'Command1')
        run_action(sk, close_cmd)                      # Enter
        assert g._WC.edit.card.notes == 'una nota' and g._WC.edit.card.title == 'Titolo X'
        assert 'Titolo X' in card_texts(sk) and 'una nota' in card_texts(sk)

        # A quick click on the list picker: the title stays, no box under the list
        click('Titolo X')                              # the title box again
        helper('Titolo XY')
        click('Le mie attività' + ARROW)
        close()
        assert g._WC.edit.card.title == 'Titolo XY' and later not in [b[0] for b in m.bangs[-3:]]
        assert card_texts(sk)[0] == 'Task list'
        run_action(sk, m.opt(card_el(sk, 'Sport, palestra'), 'LeftMouseUpAction'))
        assert 'Titolo XY' in card_texts(sk) and 'Sport, palestra' + ARROW in card_texts(sk)

        # Event again; a quick click on the start time: the title stays, the time box opens after
        click('Event')                                 # (the title box opens)
        helper('Titolo Z')
        m.bangs.clear()
        click('10:00')
        assert ['!CommandMeasure', 'MeasureTimeInput', 'ExecuteBatch 1'] not in m.bangs
        close()
        g.CardBoxes()
        assert ['!CommandMeasure', 'MeasureTimeInput', 'ExecuteBatch 1'] in m.bangs
        assert box() == ('MeasureTimeInput', 8, 'start', False) and g._WC.edit.card.title == 'Titolo Z'
        assert m.opt('MeasureTimeInput', 'OnDismissAction') == '[!CommandMeasure MeasureScript "TimeInputClosed(8)"]'
        # typed, then a quick click on Save: the time and the title go out
        helper('11:30')
        click('Save')
        assert task_params(sk)[-1].startswith('-s -f -L -m 30 ' + SCRIPT_URL + '?action=createevent&cal=&title=Titolo%20Z&start='
                                              + enc(utc_of_local(2027, 3, 3, 11, 30))), task_params(sk)[-1]
        close('MeasureTimeInput')                      # the close, later: nothing more
        assert not m.shown('CrCard') and box() is None
        answer(sk, 'OK ev1@google.com')

        # A close that never comes (the plugin did not open that box): the skin stops waiting
        g.CreateAt(3, zone_y(sk, 3, '10:20'))
        n = box()[1]
        helper('Senza chiusura')
        click('Task')
        assert box() == ('MeasureCreateInput', n, 'title', True)
        g.CardBoxes(n)                                 # 700 ms later
        assert box() == ('MeasureCreateInput', n + 1, 'title', False)
        assert m.opt('MeasureCreateInput', 'DefaultValue') == 'Senza chiusura'
        # its close, should it come after all, is ignored: the new box stays the open one
        helper('Senza chiusura!')
        g.CreateInputClosed(n)
        assert box() == ('MeasureCreateInput', n + 1, 'title', False) and os.path.exists(typed)
        assert g._WC.edit.card.title == 'Senza chiusura'

        # Everything selected and deleted, then a click elsewhere: no title (Save asks for one)
        helper('')
        close()
        assert 'Add title' in card_texts(sk)
        n = len(task_params(sk))
        click('Save')
        assert len(task_params(sk)) == n and 'Not saved: add a title' in card_texts(sk)
        assert box()[0] == 'MeasureCreateInput' and box()[2:] == ('title', False)
        g.CardClose()
        close()                                        # the box closes with the card
        assert box() is None and not os.path.exists(typed)

        # A box the plugin could not open (it got no keyboard: the helper never saw it) closes
        # at once: it opens again, once
        g.CreateAt(5, zone_y(sk, 5, '10:20'))
        n = box()[1]
        assert open(typed, encoding='utf-8').read() == 'END'
        m.bangs.clear()
        close()
        assert box() is None and [later] in m.bangs and batch not in m.bangs
        g.CardBoxes()
        assert box() == ('MeasureCreateInput', n + 1, 'title', False)
        close()                                        # again: that was the one try
        g.CardBoxes()
        assert box() is None and 'Add title' in card_texts(sk)
        g.CardClose()
        # closed later (Esc), or after the helper saw it: closed
        g.CreateAt(5, zone_y(sk, 5, '10:20'))
        clock = g._WC.edit.clock
        g._WC.edit.clock = lambda: 1e9
        close()
        g._WC.edit.clock = clock
        g.CardBoxes()
        assert box() is None and 'Add title' in card_texts(sk)
        click('Add title')
        helper('')
        close()
        g.CardBoxes()
        assert box() is None and 'Add title' in card_texts(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()


def test_type_the_times_in_the_card():
    sk = create_skin()
    try:
        m, g = sk.mock, sk.g
        parse = sk.lua.eval('function(t, e) return _WC.edit.parseClock(t, e) end')
        for text, want in [('9', 540), ('09', 540), ('930', 570), ('0930', 570), ('9:30', 570), ('9.30', 570),
                           ('9,30', 570), ('9h30', 570), ('21h', 1260), (' 9 : 30 ', 570), ('9:30 pm', 1290),
                           ('12 am', 0), ('12pm', 720), ('0:00', 0), ('23:59', 1439),
                           ('24:00', None), ('9:60', None), ('25', None), ('13 pm', None), ('abc', None), ('', None)]:
            assert parse(text, False) == want, (text, parse(text, False), want)
        assert parse('24:00', True) == 1440 and parse('0:00', True) == 1440
        g.CreateAt(2, zone_y(sk, 2, '10:20'))                      # 10:00 - 11:00
        start = card_el(sk, '10:00')
        assert m.opt(start, 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "CardTime(\'start\')"]'
        m.bangs.clear()
        press(sk)
        run_action(sk, m.opt(start, 'LeftMouseUpAction'))
        assert ['!CommandMeasure', 'MeasureTimeInput', 'ExecuteBatch 1'] in m.bangs
        assert m.opt('MeasureTimeInput', 'DefaultValue') == '10:00'
        cx, cy = int(m.opt('CrCard', 'X')), int(m.opt('CrCard', 'Y'))
        bx, by = int(m.opt('MeasureTimeInput', 'X')), int(m.opt('MeasureTimeInput', 'Y'))
        sx = int(m.opt(start, 'X'))                                 # the chip's center
        assert bx < sx < bx + int(m.opt('MeasureTimeInput', 'W')) and cy < by < cy + int(m.opt('CrCard', 'H'))
        # Enter: the start moves the event, which keeps its hour; then the title box again
        m.vars['CreateTime'] = '1430'
        m.bangs.clear()
        g.TimeSubmit()
        assert '14:30' in card_texts(sk) and '15:30' in card_texts(sk), card_texts(sk)
        assert ['!CommandMeasure', 'MeasureCreateInput', 'ExecuteBatch 1'] in m.bangs
        assert m.opt('CrDraftTx', 'Text').endswith('14:30 – 15:30')
        # The end: after the start, or nothing changes
        press(sk)
        run_action(sk, m.opt(card_el(sk, '15:30'), 'LeftMouseUpAction'))
        assert m.opt('MeasureTimeInput', 'DefaultValue') == '15:30'
        m.vars['CreateTime'] = '13'
        g.TimeSubmit()
        assert '15:30' in card_texts(sk)
        press(sk)
        run_action(sk, m.opt(card_el(sk, '15:30'), 'LeftMouseUpAction'))
        m.vars['CreateTime'] = '17:45'
        g.TimeSubmit()
        assert '14:30' in card_texts(sk) and '17:45' in card_texts(sk)
        # Esc: nothing changes; a late start keeps the event inside the day
        press(sk)
        run_action(sk, m.opt(card_el(sk, '14:30'), 'LeftMouseUpAction'))
        g.TimeInputClosed()
        assert '14:30' in card_texts(sk)
        press(sk)
        run_action(sk, m.opt(card_el(sk, '14:30'), 'LeftMouseUpAction'))
        m.vars['CreateTime'] = '23:30'
        g.TimeSubmit()
        assert '23:30' in card_texts(sk) and '24:00' in card_texts(sk), card_texts(sk)
        # the wheel still works
        g.CreateAdjust('start', -2)
        assert '23:00' in card_texts(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()
    # The edit form of an event: typed, then saved
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        g.ItemEdit()
        h0 = int(clock_of(utc(2027, 3, 3, 10))[:2])
        press(sk)
        run_action(sk, m.opt(card_el(sk, '%02d:00' % h0), 'LeftMouseUpAction'))
        m.vars['CreateTime'] = '%d:15' % (h0 + 2)
        g.TimeSubmit()
        g.ItemSave()
        assert 'start=' + enc(utc_of_local(2027, 3, 3, h0 + 2, 15)) in task_params(sk)[-1], task_params(sk)[-1]
        assert 'end=' + enc(utc_of_local(2027, 3, 3, h0 + 3, 15)) in task_params(sk)[-1]
        sk.check_clean()
    finally:
        sk.close()


def test_type_the_date_in_the_card():
    sk = create_skin()
    try:
        m, g = sk.mock, sk.g
        parse = sk.lua.eval('function(t, b, n) return _WC.edit.parseDate(t, b, n) end')
        day = sk.lua.eval('function(y, m, d) return math.floor(os.time({year=y,month=m,day=d,hour=12}) / 86400) end')
        today = day(2027, 3, 3)                                    # Wednesday
        base = day(2027, 3, 10)                                    # the date shown
        for text, want in [('oggi', (2027, 3, 3)), ('Today', (2027, 3, 3)), ('domani', (2027, 3, 4)),
                           ('tomorrow', (2027, 3, 4)), ('dopodomani', (2027, 3, 5)), ('ieri', (2027, 3, 2)),
                           ('+2', (2027, 3, 12)), ('-1', (2027, 3, 9)), ('+ 7', (2027, 3, 17)),
                           ('ven', (2027, 3, 5)), ('mer', (2027, 3, 10)), ('Lunedì', (2027, 3, 8)),
                           ('monday', (2027, 3, 8)), ('mar', (2027, 3, 9)),
                           ('31', (2027, 3, 31)), ('2', (2027, 3, 2)), ('28', (2027, 3, 28)), ('28/2', (2027, 2, 28)),
                           ('31/10', (2027, 10, 31)), ('31.10.26', (2026, 10, 31)), ('31-10-2026', (2026, 10, 31)),
                           ('2026-10-31', (2026, 10, 31)), ('31 ott', (2027, 10, 31)), ('31ottobre', (2027, 10, 31)),
                           ('Oct 31', (2027, 10, 31)), ('October 31st, 2028', (2028, 10, 31)),
                           ('ven 30 ott', (2027, 10, 30)), ('Fri 30 Oct', (2027, 10, 30)), ('mar 31 mar', (2027, 3, 31)),
                           ('1 sett', (2027, 9, 1)), ('5/1', (2028, 1, 5)), ('29 feb 2028', (2028, 2, 29)),
                           ('29/2', (2028, 2, 29)), ('10/3/2025', (2025, 3, 10))]:
            assert parse(text, base, today) == day(*want), (text, parse(text, base, today), want)
        for text in ('', 'abc', '31/02', '29 feb 2027', '32', '0', '13/13', 'ott', '1 2 3 4', '31 ott xyz', '310',
                     '1/1/123', 'gi', '31/4'):
            assert parse(text, base, today) is None, (text, parse(text, base, today))
        # a click on the date chip opens the calendar picker; right-click (or Type in the picker) opens the text box
        g.CreateAt(2, zone_y(sk, 2, '10:20'))                      # Wed 3 Mar, 10:00 - 11:00
        chip = card_el(sk, 'Wed 3 Mar')
        assert m.opt(chip, 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "CardDatePicker()"]'
        assert m.opt(chip, 'RightMouseUpAction') == '[!CommandMeasure MeasureScript "CardTime(\'date\')"]'
        assert m.opt(chip, 'MouseActionCursorName') == 'Hand'
        m.bangs.clear()
        press(sk)
        run_action(sk, m.opt(chip, 'RightMouseUpAction'))
        assert ['!CommandMeasure', 'MeasureTimeInput', 'ExecuteBatch 1'] in m.bangs
        assert m.opt('MeasureTimeInput', 'DefaultValue') == 'Wed 3 Mar'
        assert int(m.opt('MeasureTimeInput', 'W')) >= 84
        m.vars['CreateTime'] = 'domani'
        g.TimeSubmit()
        texts = card_texts(sk)
        assert 'Thu 4 Mar' in texts and '10:00' in texts and '11:00' in texts, texts
        assert int(m.opt('CrZone3', 'X')) <= int(m.opt('CrDraft', 'X')) < int(m.opt('CrZone4', 'X'))
        # Enter without a change, or a date that cannot be read: nothing changes
        for typed in ('Thu 4 Mar', '31/02'):
            press(sk)
            run_action(sk, m.opt(card_el(sk, 'Thu 4 Mar'), 'RightMouseUpAction'))
            m.vars['CreateTime'] = typed
            g.TimeSubmit()
            assert 'Thu 4 Mar' in card_texts(sk), (typed, card_texts(sk))
        # Esc: nothing changes; the wheel still works
        press(sk)
        run_action(sk, m.opt(card_el(sk, 'Thu 4 Mar'), 'RightMouseUpAction'))
        g.TimeInputClosed()
        g.CreateAdjust('date', 1)
        assert 'Fri 5 Mar' in card_texts(sk)
        # The arrows beside the chip: the day before / after, the wheel as on the chip
        prev, nxt = card_el(sk, '‹'), card_el(sk, '›')
        assert sk.tip(prev) == 'Previous day' and sk.tip(nxt) == 'Next day'
        assert m.opt(nxt, 'MouseScrollUpAction') == '[!CommandMeasure MeasureScript "CreateAdjust(\'date\', 1)"]'
        assert int(m.opt(prev, 'X')) < int(m.opt(card_el(sk, 'Fri 5 Mar'), 'X')) < int(m.opt(nxt, 'X')) \
            < int(m.opt(card_el(sk, '10:00'), 'X'))
        press(sk)
        run_action(sk, m.opt(nxt, 'LeftMouseUpAction'))
        assert 'Sat 6 Mar' in card_texts(sk) and '10:00' in card_texts(sk)
        press(sk)
        run_action(sk, m.opt(card_el(sk, '‹'), 'LeftMouseUpAction'))
        run_action(sk, m.opt(card_el(sk, '‹'), 'LeftMouseUpAction'))
        assert 'Thu 4 Mar' in card_texts(sk)
        g.CreateStep(1)
        assert 'Fri 5 Mar' in card_texts(sk), card_texts(sk)
        # a task: the date only, typed as well
        g.CreateType('task')
        press(sk)
        run_action(sk, m.opt(card_el(sk, 'Fri 5 Mar'), 'RightMouseUpAction'))
        m.vars['CreateTime'] = '9/3'
        g.TimeSubmit()
        assert 'Tue 9 Mar' in card_texts(sk), card_texts(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()
    # Italian: "mer 3 mar", the month in the case of the day
    sk = create_skin(Language='it')
    try:
        sk.g.CreateAt(2, zone_y(sk, 2, '10:20'))
        chip = card_el(sk, 'mer 3 mar')
        assert sk.tip(chip) == 'Clic: scegli data - Clic destro: scrivi - Rotellina: cambia'
        sk.g.CardClose()
        sk.check_clean()
    finally:
        sk.close()


def test_create_event_submit():
    sk = create_skin()
    try:
        m, g = sk.mock, sk.g
        g.CreateAt(2, zone_y(sk, 2, '14:00'))
        title = 'Ripasso "capitolo 3" & esercizi'
        m.vars['CreateTitle'] = title                # !SetVariable of the InputText command
        m.bangs.clear()
        g.CreateSubmit()
        assert task_params(sk) == ['-s -f -L -m 30 ' + SCRIPT_URL + '?action=createevent&cal=&title=' + enc(title)
                                   + '&start=' + enc(utc_of_local(2027, 3, 3, 14))
                                   + '&end=' + enc(utc_of_local(2027, 3, 3, 15))], task_params(sk)
        assert ['!CommandMeasure', 'MeasureTaskAction', 'Run'] in m.bangs
        assert not m.shown('CrCard') and not m.shown('CrDraft')

        def ripasso():
            return [t for t in sk.event_titles() if t.startswith('Ripasso "capitolo 3"')]
        assert len(ripasso()) == 1, sk.event_titles()
        i = event_meter(sk, 'Ripasso')
        assert 'Saved - waiting for the calendar to sync' in sk.tip('EvBg%d' % i)
        assert 'Fill Color 3,155,229,255' in m.opt('EvBg%d' % i, 'Shape')   # the color of slot 1
        # Saved: still shown until the feed has it, then once
        m.measure_values['MeasureTaskAction'] = 'OK abc999@google.com'
        g.TaskResult()
        assert len(ripasso()) == 1
        add_event(sk, 1, 'BEGIN:VEVENT\nUID:abc999@google.com\nDTSTART:%s\nDTEND:%s\nSUMMARY:%s\nEND:VEVENT\n'
                  % (utc_of_local(2027, 3, 3, 14, compact=True), utc_of_local(2027, 3, 3, 15, compact=True), title))
        g.Reload(1)
        assert len(ripasso()) == 1, sk.event_titles()
        assert 'Saved' not in sk.tip('EvBg%d' % event_meter(sk, 'Ripasso'))

        # Google refuses: the item goes away and the form comes back with the title and the reason
        g.CreateAt(2, zone_y(sk, 2, '16:00'))
        m.vars['CreateTitle'] = 'Seconda "prova"'
        g.CreateSubmit()
        assert any(t.startswith('Seconda "prova"') for t in sk.event_titles())
        m.measure_values['MeasureTaskAction'] = 'ERROR Calendar usage limits exceeded.'
        m.bangs.clear()
        g.TaskResult()
        assert not any(t.startswith('Seconda') for t in sk.event_titles())
        # (the box opens on a click only: one Rainmeter opens by itself gets no keyboard and
        # keeps the plugin from opening another)
        assert m.shown('CrCard') and ['!CommandMeasure', 'MeasureCreateInput', 'ExecuteBatch 1'] not in m.bangs
        assert 'Not saved: Calendar usage limits exceeded.' in card_texts(sk), card_texts(sk)
        assert m.opt('TbSync', 'Text').endswith('change not saved'), m.opt('TbSync', 'Text')
        run_action(sk, m.opt(card_el(sk, 'Seconda "prova"'), 'LeftMouseUpAction'))
        assert ['!CommandMeasure', 'MeasureCreateInput', 'ExecuteBatch 1'] in m.bangs
        assert m.opt('MeasureCreateInput', 'DefaultValue') == 'Seconda "prova"'
        # Enter on the title as it was saves the real one (with its quotes)
        m.vars['CreateTitle'] = 'Seconda \\"prova\\"'
        g.CreateSubmit()
        assert task_params(sk)[-1].split('&title=')[1].startswith(enc('Seconda "prova"') + '&'), task_params(sk)[-1]
        # Enter on an empty title only closes the box
        m.measure_values['MeasureTaskAction'] = 'OK x@google.com'
        g.TaskResult()
        g.CreateAt(2, zone_y(sk, 2, '17:00'))
        n = len(task_params(sk))
        m.vars['CreateTitle'] = '   '
        g.CreateSubmit()
        assert len(task_params(sk)) == n and m.shown('CrCard') and 'Add title' in card_texts(sk)
        sk.check_clean()
    finally:
        sk.close()


def test_create_task_from_all_day_row():
    sk = create_skin(TasksToken='s3cret')
    try:
        m, g = sk.mock, sk.g
        assert m.shown('CrAdZone4') and m.opt('CrAdZone4', 'LeftMouseUpAction') is None  # static in the .ini
        friday = [j for j in sk.all_day().values() if chip_col(sk, j) == 4]
        g.CreateAllDay(4)
        texts = card_texts(sk)
        assert 'Fri 5 Mar' in texts and 'My Tasks' in texts and 'More options' not in texts, texts
        assert m.opt(card_el(sk, 'Task'), 'FontColor') == '4,30,73,255'
        assert m.opt('CrDraft', 'Y') == str(56 + 68 + 3 + len(friday) * 22) and m.opt('CrDraftTx', 'Text') == '○ (no title)'
        assert 'Fill Color 142,36,170,255' in m.opt('CrDraft', 'Shape')     # the tasks' slot color
        m.vars['CreateTitle'] = 'Consegna'
        g.CreateSubmit()
        assert task_params(sk) == ['-s -f -L -m 30 ' + SCRIPT_URL + '?action=createtask&list=%40default'
                                   '&title=Consegna&due=2027-03-05&token=s3cret'], task_params(sk)
        i = sk.all_day()['○ Consegna']
        assert chip_col(sk, i) == 4 and not m.shown('ADChk%d' % i)
        assert m.opt('ADBg%d' % i, 'LeftMouseDownAction') == NO_DRAG    # not draggable before it syncs
        m.bangs.clear()
        m.measure_values['MeasureTaskAction'] = 'OK newtask1'
        g.TaskResult()
        assert ['!CommandMeasure', 'MeasureICS3', 'Update'] in m.bangs
        add_event(sk, 3, 'BEGIN:VEVENT\nUID:newtask1@tasks.google.com\nDTSTART;VALUE=DATE:20270305\n'
                         'SUMMARY:Consegna\nX-WC-TASK:NEEDS-ACTION\nX-WC-TASKLIST:L1\nX-WC-TASKID:newtask1\nEND:VEVENT\n')
        g.Reload(3)
        assert list(sk.all_day()).count('○ Consegna') == 1
        i = sk.all_day()['○ Consegna']
        assert m.shown('ADChk%d' % i)                                 # from the feed: checkable again
        # An all-day event from the all-day row: Event keeps "All day"
        g.CreateAllDay(1)
        press(sk)
        g.CreateType('event')
        assert 'Tue 2 Mar' in card_texts(sk) and '09:00' not in card_texts(sk)
        m.vars['CreateTitle'] = 'Gita'
        g.CreateSubmit()
        assert task_params(sk)[-1].endswith('?action=createevent&cal=&title=Gita&date=2027-03-02&days=1&token=s3cret')
        # The day number adds a task too
        assert m.opt('DayNum2', 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "CreateAllDay(2)"]'
        assert sk.tip('DayNum2') == 'Click: add a task'
        sk.check_clean()
    finally:
        sk.close()


def test_create_without_the_script():
    sk = create_skin(script=False)
    try:
        m, g = sk.mock, sk.g
        assert sk.tip('DayNum2') == 'Click: add an event'
        g.CreateAt(2, zone_y(sk, 2, '10:00'))
        texts = card_texts(sk)
        assert 'Open in Google Calendar' in texts and 'Task' not in texts and 'More options' not in texts, texts
        assert sk.tip('DayNum2') == ''                # under the card: no tooltip of the items
        m.vars['CreateTitle'] = 'Cena'
        m.bangs.clear()
        g.CreateSubmit()
        url = ('https://calendar.google.com/calendar/render?action=TEMPLATE&text=Cena&dates='
               + utc_of_local(2027, 3, 3, 10, compact=True) + '/' + utc_of_local(2027, 3, 3, 11, compact=True)
               + '&authuser=me%40example.com')
        assert ['["%s"]' % url] in m.bangs, m.bangs
        assert not task_params(sk) and not m.shown('CrCard')
        # A task cannot be made without the script: the all-day row makes an all-day event
        g.CreateAllDay(4)
        assert 'Task' not in card_texts(sk)
        m.bangs.clear()
        g.CreateMore()
        assert [['["https://calendar.google.com/calendar/render?action=TEMPLATE&text=&dates=20270305/20270306'
                 '&authuser=me%40example.com"]']] == [b for b in m.bangs if b[0].startswith('["https://')]
        sk.check_clean()
    finally:
        sk.close()


def test_create_zones_are_under_the_items():
    order = ini_order()
    for z in ('CrZone6', 'CrAdZone6'):
        assert order.index('Grid') < order.index(z) < order.index('ADBg1') < order.index('EvBg1'), z
    assert order.index('EvD80') < order.index('CrDraft') < order.index('HidUpBg0')
    assert order.index('DragZone41') < order.index('DragSlot1') < order.index('CrDismiss') < order.index('CrCard')
    assert order.index('CrCard') < order.index('CrTx1') < order.index('ToastBg')
    # the line of the current time goes under an open card
    assert order.index('EvBg80') < order.index('NowLine') < order.index('CrDismiss')
    # Clicks on the hours and on the events: the events keep their own click
    sk = create_skin()
    try:
        i = event_meter(sk, 'Attività')
        # (an event the skin may change is pressed to drag it; its click comes through the drop)
        assert sk.mock.opt('EvBg%d' % i, 'LeftMouseDownAction') ==             '[!CommandMeasure MeasureScript "DragEvent(%d, $MouseY$+0, $MouseX$+0)"]' % i
        assert sk.mock.opt('EvBg%d' % i, 'RightMouseUpAction') == '[!CommandMeasure MeasureScript "ItemCard(\'ev\', %d)"]' % i
        # The month view has no zones
        sk.g.SetView('month')
        assert not any(sk.mock.shown('CrZone%d' % c) or sk.mock.shown('CrAdZone%d' % c) for c in range(7))
        sk.check_clean()
    finally:
        sk.close()


def test_settings_turn_off_creating_and_dragging():
    sk = create_skin()
    try:
        today_x = int(sk.mock.opt('BtnToday', 'X'))
        assert sk.mock.opt('DayNum2', 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "CreateAllDay(2)"]'
    finally:
        sk.close()
    sk = create_skin(ClickToCreate='0', ShowCreateButton='0', DragToMove='0')
    try:
        m, g = sk.mock, sk.g
        # No "+": the buttons take its place
        assert not m.shown('CrNew') and not m.shown('CrNewTx') and sk.tip('CrNew') == ''
        assert int(m.opt('BtnToday', 'X')) == today_x - 42
        # Empty spots: no click, but the zones stay (a press on the grid must not move the skin)
        for c in range(7):
            assert m.shown('CrZone%d' % c) and m.opt('CrZone%d' % c, 'LeftMouseUpAction') == ''
            assert m.opt('CrAdZone%d' % c, 'LeftMouseUpAction') == ''
        assert m.opt('DayNum2', 'LeftMouseUpAction') is None and sk.tip('DayNum2') == ''
        assert m.opt('DayNum2', 'MouseActionCursor') == '0'
        # Events and tasks keep their click, right-click and the harmless press
        i = event_meter(sk, 'Attività')
        assert m.opt('EvBg%d' % i, 'LeftMouseDownAction') == NO_DRAG
        assert m.opt('EvBg%d' % i, 'LeftMouseUpAction').startswith('["https://')
        assert m.opt('EvBg%d' % i, 'RightMouseUpAction') == '[!CommandMeasure MeasureScript "ItemCard(\'ev\', %d)"]' % i
        assert 'Drag' not in sk.tip('EvBg%d' % i)
        j = task_chip(sk)
        assert m.opt('ADBg%d' % j, 'LeftMouseDownAction') == NO_DRAG and 'Drag' not in sk.tip('ADBg%d' % j)
        assert m.opt('ADBg%d' % j, 'LeftMouseUpAction') != ''
        g.SetView('month')
        assert not any((m.opt('MLn%d' % k, 'LeftMouseDownAction') or NO_DRAG) != NO_DRAG for k in range(1, 211))
        sk.check_clean()
    finally:
        sk.close()
    # RightClickCard=0: the right click shows the skin menu again, and the tooltips do not offer it
    sk = create_skin(RightClickCard='0')
    try:
        m, g = sk.mock, sk.g
        i = event_meter(sk, 'Attività')
        for meter in ('EvBg%d' % i, 'EvT%d' % i):
            assert m.opt(meter, 'RightMouseUpAction') == '', meter
        assert 'Right-click' not in sk.tip('EvBg%d' % i) and 'Drag' in sk.tip('EvBg%d' % i)
        j = task_chip(sk)
        assert m.opt('ADBg%d' % j, 'RightMouseUpAction') == '' and 'Right-click' not in sk.tip('ADBg%d' % j)
        assert not sk.tip('ADBg%d' % j).endswith('#CRLF#')
        g.SetView('month')
        assert not any(m.opt('MLn%d' % k, 'RightMouseUpAction') for k in range(1, 211))
        sk.check_clean()
    finally:
        sk.close()


def test_settings_new_event_length_and_undo_time():
    sk = create_skin(NewEventMinutes='30')
    try:
        sk.g.CreateAt(2, zone_y(sk, 2, '10:20'))
        assert '10:00' in card_texts(sk) and '10:30' in card_texts(sk), card_texts(sk)
        sk.g.CardClose()
    finally:
        sk.close()
    sk = edit_skin(UndoSeconds='3')
    try:
        m, g = sk.mock, sk.g
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        g.ItemDelete('one')
        sk.at(2027, 3, 3, 8, 0, 2)
        g.Tick()
        assert not task_params(sk) and m.shown('ToastBg')
        sk.at(2027, 3, 3, 8, 0, 4)
        g.Tick()
        assert task_params(sk) and not m.shown('ToastBg')
        sk.check_clean()
    finally:
        sk.close()


# ---------------------------------------------------------------------------
# Details, editing and deleting (cards)
# ---------------------------------------------------------------------------
EDIT_ICS = GOOGLE_ICS.replace('END:VCALENDAR\r\n', (
    "BEGIN:VEVENT\r\nUID:inv@google.com\r\nDTSTART:20270304T130000Z\r\nDTEND:20270304T140000Z\r\n"
    "SUMMARY:Invito\r\nORGANIZER;CN=Other:mailto:Other@Example.com\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:mine@google.com\r\nDTSTART:20270305T130000Z\r\nDTEND:20270305T140000Z\r\n"
    "SUMMARY:Mia riunione\r\nORGANIZER:mailto:me@example.com\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:trip@google.com\r\nDTSTART;VALUE=DATE:20270304\r\nDTEND;VALUE=DATE:20270306\r\n"
    "SUMMARY:Gita\r\nEND:VEVENT\r\n"
    "END:VCALENDAR\r\n"))


def edit_skin(tasks='tasks.ics', **kw):
    kw.setdefault('IcalUrl3', SCRIPT_URL)
    sk = Skin(**kw)
    open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(EDIT_ICS)
    shutil.copy(os.path.join(FIXTURES, tasks), os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics'))
    sk.start(2027, 3, 3, 8)
    return sk


GHOST_ICS = EDIT_ICS.replace('END:VCALENDAR\r\n', (
    # Google's iCal address lists the tasks that have a time as free events
    "BEGIN:VEVENT\r\nUID:ghost1@google.com\r\nDTSTART:20270303T140000Z\r\nDTEND:20270303T150000Z\r\n"
    "SUMMARY:Simulazione Tema di Esame\r\nCLASS:PRIVATE\r\nTRANSP:TRANSPARENT\r\nEND:VEVENT\r\n"
    "BEGIN:VEVENT\r\nUID:ghost2@google.com\r\nDTSTART:20270302T090000Z\r\nDTEND:20270302T093000Z\r\n"
    "SUMMARY:Esercizi\\, parte 2\r\nTRANSP:TRANSPARENT\r\nEND:VEVENT\r\n"
    # a real event with a task's title stays
    "BEGIN:VEVENT\r\nUID:real@google.com\r\nDTSTART:20270301T090000Z\r\nDTEND:20270301T100000Z\r\n"
    "SUMMARY:Ripasso\r\nTRANSP:OPAQUE\r\nEND:VEVENT\r\n"
    "END:VCALENDAR\r\n"))


def test_short_events_show_their_place():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        extra = (
            "BEGIN:VEVENT\r\nUID:appt@example.com\r\nDTSTART:20270304T163000Z\r\nDTEND:20270304T173000Z\r\n"
            "SUMMARY:Appuntamento\r\nLOCATION:Via Roma\\, 12\r\nEND:VEVENT\r\n"
            "BEGIN:VEVENT\r\nUID:short@google.com\r\nDTSTART:20270305T163000Z\r\nDTEND:20270305T170000Z\r\n"
            "SUMMARY:Breve\r\nLOCATION:Sala 2\r\nEND:VEVENT\r\n"
            "BEGIN:VEVENT\r\nUID:mid@google.com\r\nDTSTART:20270302T163000Z\r\nDTEND:20270302T171500Z\r\n"
            "SUMMARY:Medio\r\nLOCATION:Sala 3\r\nEND:VEVENT\r\n"
            "BEGIN:VEVENT\r\nUID:long@google.com\r\nDTSTART:20270306T090000Z\r\nDTEND:20270306T120000Z\r\n"
            "SUMMARY:Lungo\r\nLOCATION:Aula 5\r\nEND:VEVENT\r\n")
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(
            EDIT_ICS.replace('END:VCALENDAR\r\n', extra + 'END:VCALENDAR\r\n'))
        g.Reload(1)

        def lines(title):
            i = list(event_meters(sk, title).values())[0]
            text = m.opt('EvT%d' % i, 'Text')
            if m.shown('EvD%d' % i):
                text += '#CRLF#' + m.opt('EvD%d' % i, 'Text')
            return text.split('#CRLF#')
        start = clock_of(utc(2027, 3, 4, 16, 30))
        # one hour: the title, then the start and the place on one line
        assert lines('Appuntamento') == ['Appuntamento', start + ', Via Roma, 12'], lines('Appuntamento')
        # 45 minutes: still the title on its own line, like Google Calendar (less padding)
        mid = clock_of(utc(2027, 3, 2, 16, 30))
        assert lines('Medio') == ['Medio', mid + ', Sala 3'], lines('Medio')
        i = list(event_meters(sk, 'Medio').values())[0]
        assert int(m.opt('EvD%d' % i, 'Y')) + 16 <= int(m.opt('EvBg%d' % i, 'Y')) + int(m.opt('EvBg%d' % i, 'H')) + 2
        # half an hour: everything on the title's line
        assert lines('Breve') == ['Breve, ' + start + ', Sala 2'], lines('Breve')
        # tall boxes keep the time range and the place on lines of their own
        assert lines('Lungo')[1:3] == ['%s – %s' % (clock_of(utc(2027, 3, 6, 9)), clock_of(utc(2027, 3, 6, 12))), 'Aula 5']
        sk.check_clean()
    finally:
        sk.close()


def test_low_box_keeps_its_line_inside():
    # Every hour visible: a short event gets the smallest box (16 px at 9pt, >= lh at 10pt);
    # its one line stays strictly inside the box instead of running past the bottom
    for pt in ('9', '10'):
        sk = edit_skin(StartHour='0', EndHour='24', FontSize=pt)
        try:
            m, g = sk.mock, sk.g
            extra = ("BEGIN:VEVENT\r\nUID:tiny@google.com\r\nDTSTART:20270301T163000Z\r\nDTEND:20270301T164500Z\r\n"
                     "SUMMARY:Minimo\r\nEND:VEVENT\r\n")
            open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(
                EDIT_ICS.replace('END:VCALENDAR\r\n', extra + 'END:VCALENDAR\r\n'))
            g.Reload(1)
            i = list(event_meters(sk, 'Minimo').values())[0]
            top, h = int(m.opt('EvBg%d' % i, 'Y')), int(m.opt('EvBg%d' % i, 'H'))
            ty, th = int(m.opt('EvT%d' % i, 'Y')), int(m.opt('EvT%d' % i, 'H'))
            assert h < 20 and top <= ty and ty + th <= top + h, (pt, top, h, ty, th)
            sk.check_clean()
        finally:
            sk.close()


def test_bottom_clipped_event_does_not_overflow_into_bottom_margin():
    # Events starting right before EndHour (20:00) must stay strictly above gridBottom:
    # - 19:45-21:45 (stub too short for text): box clipped above gridBottom, title hidden,
    #   and the column's "▼ 1" indicator flags it so clicking scrolls it into full view.
    # - 19:57-21:00 (< 4px inside grid): no stub drawn outside gridBottom, flagged in "▼ 1".
    # - 19:30-21:00 (tall enough for one line): box and title stay strictly inside gridBottom.
    sk = edit_skin(Width='1013', Height='755', StartHour='8', EndHour='20', FontSize='10', HideEmptyHours='0')
    try:
        m, g = sk.mock, sk.g
        ics = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"
            "BEGIN:VEVENT\r\nUID:clip15@google.com\r\nDTSTART:20270304T194500\r\nDTEND:20270304T214500\r\n"
            "SUMMARY:Incontro con Arianna\r\nEND:VEVENT\r\n"
            "BEGIN:VEVENT\r\nUID:clip03@google.com\r\nDTSTART:20270305T195700\r\nDTEND:20270305T210000\r\n"
            "SUMMARY:Quasi fuori\r\nEND:VEVENT\r\n"
            "BEGIN:VEVENT\r\nUID:clip30@google.com\r\nDTSTART:20270302T193000\r\nDTEND:20270302T210000\r\n"
            "SUMMARY:Cena presto\r\nEND:VEVENT\r\n"
            "END:VCALENDAR\r\n")
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(ics)
        g.Reload(1)
        grid_bottom = 755 - 28  # 727

        # Every shown event box and text meter must stay strictly above gridBottom
        for i in range(1, 81):
            if m.shown('EvBg%d' % i):
                top, h = int(m.opt('EvBg%d' % i, 'Y')), int(m.opt('EvBg%d' % i, 'H'))
                assert top + h <= grid_bottom - 1, (i, top, h, grid_bottom)
                if m.shown('EvT%d' % i):
                    ty, th = int(m.opt('EvT%d' % i, 'Y')), int(m.opt('EvT%d' % i, 'H'))
                    assert top <= ty and ty + th <= top + h, (i, top, h, ty, th)
                if m.shown('EvD%d' % i):
                    dy, dh = int(m.opt('EvD%d' % i, 'Y')), int(m.opt('EvD%d' % i, 'H'))
                    assert top <= dy and dy + dh <= top + h, (i, top, h, dy, dh)

        # Thursday (col 3): 19:45-21:45 has a clipped stub (no overflowing title) + "▼ 1" badge
        stub = [i for i in range(1, 81) if m.shown('EvBg%d' % i) and 'Incontro con Arianna' in sk.tip('EvBg%d' % i)]
        assert len(stub) == 1, stub
        assert not m.shown('EvT%d' % stub[0]) and not m.shown('EvD%d' % stub[0])
        assert m.shown('HidDn3') and m.opt('HidDn3', 'Text') == '▼ 1'
        assert 'Incontro con Arianna' in sk.tip('HidDn3')

        # Friday (col 4): 19:57-21:00 has < 4px inside the grid -> no stub drawn, shown in "▼ 1"
        tiny = [i for i in range(1, 81) if m.shown('EvBg%d' % i) and 'Quasi fuori' in sk.tip('EvBg%d' % i)]
        assert tiny == [], tiny
        assert m.shown('HidDn4') and 'Quasi fuori' in sk.tip('HidDn4')

        # Tuesday (col 1): 19:30-21:00 fits one line cleanly inside its clipped box
        fit = event_meter(sk, 'Cena presto')
        assert m.shown('EvT%d' % fit) and not m.shown('HidDn1')

        # Clicking Thursday's "▼ 1" scrolls down so "Incontro con Arianna" shows with its title
        run_action(sk, m.opt('HidDn3', 'LeftMouseUpAction'))
        assert not m.shown('HidDn3')
        shown_idx = event_meter(sk, 'Incontro con')
        assert m.shown('EvT%d' % shown_idx)
        sk.check_clean()
    finally:
        sk.close()


def test_task_with_a_time_shows_once():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(GHOST_ICS)
        g.Reload(1)
        chips = sk.all_day()
        assert not any(t.startswith('○ Simulazione') or t.startswith('✓ Esercizi') for t in chips), chips
        assert '○ Ripasso' in chips and list(event_meters(sk, 'Ripasso')) == [0]
        assert list(event_meters(sk, '✓ Eserci')) == [1]
        cols = event_meters(sk, '○ Simulazione')
        assert list(cols) == [2], cols
        i = cols[2]
        assert not event_meters(sk, 'Simulazione')                  # the free event is left out
        h0 = int(clock_of(utc(2027, 3, 3, 14))[:2])
        assert '%02d:00 – %02d:00' % (h0, h0 + 1) in m.opt('EvT%d' % i, 'Text') + m.opt('EvD%d' % i, 'Text')
        assert sk.tip('EvBg%d' % i).split('#CRLF#')[2] == 'Task · Le mie attività'
        assert m.opt('EvBg%d' % i, 'LeftMouseDownAction') == NO_DRAG  # a task is not dragged by its time
        # The card: a task at that time; editing keeps only the date
        texts = open_card(sk, 'EvBg%d' % i)
        assert 'Mark complete' in texts and any('%02d:00' % h0 in t for t in texts), texts
        g.ItemEdit()
        assert not any('%02d:00' % h0 in t for t in card_texts(sk)), card_texts(sk)
        g.CardClose()
        # Completed from the card: it stays at its time, with the check mark
        open_card(sk, 'EvBg%d' % i)
        g.ItemToggle()
        assert list(event_meters(sk, '✓ Simulazione')) == [2]
        # struck through like Google Calendar, title and time (not the check mark)
        assert m.opt('EvT%d' % i, 'InlineSetting') == 'Strikethrough'
        assert m.opt('EvT%d' % i, 'InlinePattern') == '(?s)^\\S+ (.*)$'
        assert m.opt('EvD%d' % i, 'InlineSetting') == 'Strikethrough'
        assert m.opt('EvT%d' % event_meters(sk, 'Ripasso')[0], 'InlineSetting') == ''
        assert 'action=complete' in task_params(sk)[-1]
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        # Deleted: the free event does not come back while Google's address still has it
        open_card(sk, 'EvBg%d' % event_meters(sk, '✓ Simulazione')[2])
        g.ItemDelete('one')
        assert not event_meters(sk, '✓ Simulazione') and not event_meters(sk, 'Simulazione')
        g.ItemUndo()
        # Moved to another day: an all-day task there, the free event still hidden
        open_card(sk, 'EvBg%d' % event_meters(sk, '✓ Simulazione')[2])
        g.ItemEdit()
        g.CreateAdjust('date', 1)
        g.ItemSave()
        assert not event_meters(sk, 'Simulazione') and not event_meters(sk, '✓ Simulazione')
        assert chip_col(sk, sk.all_day()['✓ Simulazione Tema di Esame']) == 3
        g.SetView('month')
        assert not any((m.opt('MLn%d' % k, 'Text') or '').endswith(' Simulazione Tema di Esame') and m.shown('MLn%d' % k)
                       and (m.opt('MLn%d' % k, 'Text') or '')[:1].isdigit() for k in range(1, 211))
        sk.check_clean()
    finally:
        sk.close()


def event_meters(sk, title):
    """Shown event meters of a title as {day column: index}."""
    return {int((int(sk.mock.opt('EvBg%d' % i, 'X')) - 64) // DAY_W): i for i in range(1, 81)
            if sk.mock.shown('EvT%d' % i) and sk.mock.opt('EvT%d' % i, 'Text').startswith(title)}


def open_card(sk, meter):
    run_action(sk, sk.mock.opt(meter, 'RightMouseUpAction'))
    assert sk.mock.shown('CrCard')
    return card_texts(sk)


def test_item_card_details_and_read_only():
    sk = edit_skin(IcalUrl2=HOLIDAY_URL)
    try:
        m, g = sk.mock, sk.g
        shutil.copy(os.path.join(FIXTURES, 'holidays.ics'), os.path.join(sk.dir, 'DownloadFile', 'calendar2.ics'))
        g.Reload(2)
        i = event_meter(sk, 'Lezione')
        for meter in ('EvBg%d' % i, 'EvT%d' % i):
            assert m.opt(meter, 'RightMouseUpAction') == '[!CommandMeasure MeasureScript "ItemCard(\'ev\', %d)"]' % i
        assert sk.tip('EvBg%d' % i).endswith('#CRLF#Right-click: details, edit, delete#CRLF#Drag: move this event')
        texts = open_card(sk, 'EvBg%d' % i)
        when = 'Wed 3 Mar · %s – %s' % (clock_of(utc(2027, 3, 3, 10)), clock_of(utc(2027, 3, 3, 11)))
        assert texts[0] == 'Lezione' and when in texts, texts
        assert 'Aula 3.0.3#CRLF#Portare il libro & appunti' in texts, texts
        for t in ('Open in Google', 'Open link', 'Edit', 'Delete'):
            assert t in texts, (t, texts)
        assert m.opt(card_el(sk, 'Delete'), 'FontColor') == '234,67,53,255'
        assert m.opt(card_el(sk, 'Open link'), 'LeftMouseUpAction') == \
            '["https://meet.google.com/abc-defg-hij"][!CommandMeasure MeasureScript "CardClose()"]'
        assert not m.shown('CrDraft')
        # beside the event's column
        assert int(m.opt('CrCard', 'X')) + 12 == int(64 + 3 * DAY_W + 0.5) + 8
        # A click outside closes it; a right click too
        assert m.opt('CrDismiss', 'LeftMouseUpAction') is None    # static in the .ini: CardClose()
        g.CardClose()
        # Recurring: how it repeats
        texts = open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[2])
        assert any(t.endswith('#CRLF#Every day') for t in texts) and 'Edit' in texts, texts
        g.CardClose()
        # Read-only: an invitation of someone else, a holiday; my own meeting is not
        texts = open_card(sk, 'EvBg%d' % event_meter(sk, 'Invito'))
        assert 'Organised by other@example.com' in texts and 'Edit' not in texts and 'Delete' not in texts, texts
        assert 'Open in Google' in texts
        g.CardClose()
        assert 'Edit' in open_card(sk, 'EvBg%d' % event_meter(sk, 'Mia riunione'))
        g.CardClose()
        texts = open_card(sk, 'ADBg%d' % sk.all_day()['Festa di prova'])
        assert 'Holiday calendar - read only' in texts and 'Delete' not in texts, texts
        g.CardClose()
        # A task: complete it from the card
        texts = open_card(sk, 'ADBg%d' % task_chip(sk))
        assert texts[:2] == ['Simulazione Tema di Esame', 'Wed 3 Mar#CRLF#Task · Le mie attività'] and 'Mark complete' in texts, texts
        g.ItemToggle()
        assert not m.shown('CrCard') and task_params(sk)[-1].endswith('?action=complete&list=L1&task=t-open')
        # Tasks of an older script: read-only, with what to do
        texts = open_card(sk, 'ADBg%d' % sk.all_day()['○ Ripasso'])
        assert 'Edit' not in texts and any('GoogleTasksFeed.gs' in t for t in texts), texts
        g.CardClose()
        # "+N more" has no card
        more = [v for k, v in sk.all_day().items() if k.startswith('+')]
        assert all(m.opt('ADBg%d' % j, 'RightMouseUpAction') == '' for j in more)
        sk.check_clean()
    finally:
        sk.close()
    # Without the Tasks script events are read-only, with the reason
    sk = edit_skin(IcalUrl3='')
    try:
        texts = open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        assert 'Edit' not in texts and any('GoogleTasksFeed.gs' in t for t in texts), texts
        sk.check_clean()
    finally:
        sk.close()


def test_delete_event_with_undo():
    sk = edit_skin(Language='it')
    try:
        m, g = sk.mock, sk.g

        def lezione():
            return any(t.startswith('Lezione') for t in sk.event_titles())
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        run_action(sk, m.opt(card_el(sk, 'Elimina'), 'LeftMouseUpAction'))
        assert not lezione() and not m.shown('CrCard')
        assert m.shown('ToastBg') and m.opt('ToastTx', 'Text') == 'Evento eliminato' and m.opt('ToastAct', 'Text') == 'Annulla'
        assert m.opt('ToastAct', 'FontColor') == '168,199,250,255'
        assert ['!EnableMeasure', 'MeasureTick'] in m.bangs and not task_params(sk)
        m.bangs.clear()
        g.ItemUndo()
        assert lezione() and not m.shown('ToastBg') and not task_params(sk)
        assert ['!DisableMeasure', 'MeasureTick'] in m.bangs
        # Deleted again: sent 8 s later
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        g.ItemDelete('one')
        sk.at(2027, 3, 3, 8, 0, 5)
        g.Tick()
        assert not task_params(sk) and m.shown('ToastBg')
        sk.at(2027, 3, 3, 8, 0, 9)
        g.Tick()
        assert task_params(sk) == ['-s -f -L -m 30 ' + SCRIPT_URL
                                   + '?action=deleteevent&cal=me%40example.com&uid=abc123%40google.com&scope=one']
        assert not m.shown('ToastBg') and not lezione()
        # Google refuses: it comes back, and the toolbar says so
        m.measure_values['MeasureTaskAction'] = 'ERROR Forbidden'
        g.TaskResult()
        assert lezione() and m.opt('TbSync', 'Text').endswith('modifica non salvata'), m.opt('TbSync', 'Text')
        assert 'Google: Forbidden' in sk.tip('TbSync')
        # Saved: hidden while the feed still has it, then the feed drops it
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        g.ItemDelete('one')
        sk.at(2027, 3, 3, 8, 0, 20)
        g.Tick()
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        g.Reload(1)
        assert not lezione()
        path = os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics')
        text = open(path, encoding='utf-8', newline='').read()
        start = text.index('BEGIN:VEVENT\r\nUID:abc123')
        without = text[:start] + text[text.index('END:VEVENT\r\n', start) + 12:]
        open(path, 'w', encoding='utf-8', newline='').write(without)
        g.Reload(1)
        assert not lezione()
        # ...the local change is gone: the event shows again if it comes back
        open(path, 'w', encoding='utf-8', newline='').write(text)
        g.Reload(1)
        assert lezione()
        # A second deletion within 8 s sends the first at once
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        g.ItemDelete('one')
        n = len(task_params(sk))
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Invito'))
        assert 'Elimina' not in card_texts(sk)
        g.CardClose()
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Mia riunione'))
        g.ItemDelete('one')
        assert len(task_params(sk)) == n + 1 and 'uid=abc123' in task_params(sk)[-1]
        # Kept at most a day while the feed still has it
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        sk.at(2027, 3, 4, 9)
        g.Reload(1)
        assert lezione()
        sk.check_clean()
    finally:
        sk.close()


def test_delete_recurring_event():
    sk = edit_skin(TasksToken='t')
    try:
        m, g = sk.mock, sk.g
        assert sorted(event_meters(sk, 'Daily')) == [0, 1, 2, 3, 4]
        texts = open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[2])
        assert m.opt(card_el(sk, 'Delete'), 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "ItemDeleteAsk(1)"]'
        g.ItemDeleteAsk(1)
        texts = card_texts(sk)
        assert 'Delete recurring event:' in texts and 'This event' in texts and 'All events' in texts and 'Cancel' in texts
        g.ItemDeleteAsk(0)
        assert 'Edit' in card_texts(sk)
        g.ItemDeleteAsk(1)
        g.ItemDelete('one')
        assert sorted(event_meters(sk, 'Daily')) == [0, 1, 3, 4]
        sk.at(2027, 3, 3, 8, 0, 9)
        g.Tick()
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL + '?action=deleteevent&cal=me%40example.com'
                                       '&uid=rec%40google.com&orig=2027-03-03T09%3A00%3A00Z&scope=one&token=t')
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        # All events
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[0])
        g.ItemDelete('all')
        assert event_meters(sk, 'Daily') == {}
        sk.at(2027, 3, 3, 8, 0, 20)
        g.Tick()
        assert task_params(sk)[-1].endswith('&uid=rec%40google.com&orig=2027-03-01T09%3A00%3A00Z&scope=all&token=t')
        g.TaskResult()
        g.ShiftWeek(1)
        g.ShiftWeek(-1)
        assert event_meters(sk, 'Daily') == {}
        sk.check_clean()
    finally:
        sk.close()


def test_edit_task_and_events():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        # A task: new title and two days later
        open_card(sk, 'ADBg%d' % task_chip(sk))
        g.ItemEdit()
        assert m.opt('MeasureCreateInput', 'DefaultValue') == 'Simulazione Tema di Esame'
        texts = card_texts(sk)
        assert 'Wed 3 Mar' in texts and 'Save' in texts and 'Cancel' in texts and '00:00' not in texts, texts
        g.CreateAdjust('date', 2)
        m.vars['CreateTitle'] = 'Nuovo titolo'
        g.CreateSubmit()                                  # Enter saves
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL
                                       + '?action=edittask&list=L1&task=t-open&title=Nuovo%20titolo&due=2027-03-05')
        assert chip_col(sk, sk.all_day()['○ Nuovo titolo']) == 4 and not m.shown('CrCard')
        m.measure_values['MeasureTaskAction'] = 'ERROR Backend Error'
        g.TaskResult()
        assert chip_col(sk, task_chip(sk)) == 2           # back
        # Only the title: the date is not sent again (it could drop a time set in Google)
        open_card(sk, 'ADBg%d' % task_chip(sk))
        g.ItemEdit()
        m.vars['CreateTitle'] = 'Solo titolo'
        g.CreateSubmit()
        assert task_params(sk)[-1].endswith('?action=edittask&list=L1&task=t-open&title=Solo%20titolo'), task_params(sk)[-1]
        m.measure_values['MeasureTaskAction'] = 'ERROR Backend Error'
        g.TaskResult()
        # Saved without changes: nothing is sent
        n = len(task_params(sk))
        open_card(sk, 'ADBg%d' % task_chip(sk))
        g.ItemEdit()
        g.ItemSave()
        assert len(task_params(sk)) == n and not m.shown('CrCard')
        # Delete a task
        open_card(sk, 'ADBg%d' % task_chip(sk))
        g.ItemDelete('one')
        assert not any(k.startswith('○ Simulazione') for k in sk.all_day())
        assert m.opt('ToastTx', 'Text') == 'Task deleted'
        sk.at(2027, 3, 3, 8, 0, 9)
        g.Tick()
        assert task_params(sk)[-1].endswith('?action=deletetask&list=L1&task=t-open')
        m.measure_values['MeasureTaskAction'] = 'OK'
        m.bangs.clear()
        g.TaskResult()
        assert ['!CommandMeasure', 'MeasureICS3', 'Update'] in m.bangs
        assert not any(k.startswith('○ Simulazione') for k in sk.all_day())

        # One occurrence of a recurring event, 30 minutes later; Save with the mouse
        before = {c: int(m.opt('EvBg%d' % i, 'Y')) for c, i in event_meters(sk, 'Daily').items()}
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[2])
        g.ItemEdit()
        assert 'Only this event will change' in card_texts(sk)
        g.CreateInputClosed()
        g.CreateAdjust('start', 2)
        run_action(sk, m.opt(card_el(sk, 'Save'), 'LeftMouseUpAction'))
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL + '?action=editevent&cal=me%40example.com'
                                       '&uid=rec%40google.com&orig=2027-03-03T09%3A00%3A00Z'
                                       '&start=2027-03-03T09%3A30%3A00Z&end=2027-03-03T10%3A00%3A00Z'), task_params(sk)[-1]
        after = {c: int(m.opt('EvBg%d' % i, 'Y')) for c, i in event_meters(sk, 'Daily').items()}
        assert after[2] > before[2] and all(after[c] == before[c] for c in (0, 1, 3, 4)), (before, after)
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        # The feed gets the modified occurrence: shown once, where Google has it
        add_event(sk, 1, 'BEGIN:VEVENT\nUID:rec@google.com\nRECURRENCE-ID:20270303T090000Z\n'
                         'DTSTART:20270303T093000Z\nDTEND:20270303T100000Z\nSUMMARY:Daily\nEND:VEVENT\n')
        g.Reload(1)
        assert sorted(event_meters(sk, 'Daily')) == [0, 1, 2, 3, 4]
        assert int(m.opt('EvBg%d' % event_meters(sk, 'Daily')[2], 'Y')) == after[2]
        # An all-day event over two days keeps its length
        open_card(sk, 'ADBg%d' % sk.all_day()['Gita'])
        g.ItemEdit()
        g.CreateAdjust('date', -1)
        g.ItemSave()
        assert task_params(sk)[-1].endswith('?action=editevent&cal=me%40example.com&uid=trip%40google.com'
                                            '&date=2027-03-03&days=2')
        sk.check_clean()
    finally:
        sk.close()


def test_google_script_create_edit_delete():
    node = shutil.which('node')
    if not node:
        print('      (skipped: node not installed)')
        return
    import json
    import subprocess
    script = open(os.path.join(ROOT, 'tools', 'GoogleTasksFeed.gs'), encoding='utf-8').read()
    harness = script + r"""
var TOKEN = null, calls = [];
var PropertiesService = { getScriptProperties: function () { return { getProperty: function () { return TOKEN; } }; } };
var ContentService = { MimeType: { ICAL: 'ical' }, createTextOutput: function (s) {
  return { text: s, setMimeType: function () { return this; } }; } };
var Tasks = { Tasks: {
  insert: function (res, list) { calls.push(['tinsert', res, list]); return { id: 'T1' }; },
  patch: function (res, list, task) { calls.push(['tpatch', res, list, task]); },
  remove: function (list, task) { if (task === 'missing') throw new Error('Not Found'); calls.push(['tremove', list, task]); } } };
var EVENTS = {
  'abc@google.com': [{ id: 'abc', iCalUID: 'abc@google.com', start: { dateTime: '2027-03-03T10:00:00Z' } }],
  'CSVConvert123': [{ id: 'imp1', iCalUID: 'CSVConvert123' }],
  'rec@google.com': [{ id: 'rec_x', recurringEventId: 'rec', iCalUID: 'rec@google.com' },
                     { id: 'rec', iCalUID: 'rec@google.com', recurrence: ['RRULE:FREQ=DAILY'],
                       start: { dateTime: '2027-03-01T10:00:00+01:00', timeZone: 'Europe/Rome' },
                       end: { dateTime: '2027-03-01T10:30:00+01:00', timeZone: 'Europe/Rome' } }],
  'day@google.com': [{ id: 'dayrec', iCalUID: 'day@google.com', recurrence: ['RRULE:FREQ=WEEKLY'] }]
};
var INSTANCES = {
  rec: [{ id: 'rec_20270303T090000Z', originalStartTime: { dateTime: '2027-03-03T10:00:00+01:00' },
         start: { dateTime: '2027-03-03T10:00:00+01:00' } },
        { id: 'rec_20270304T090000Z', originalStartTime: { dateTime: '2027-03-04T10:00:00+01:00' } }],
  dayrec: [{ id: 'dayrec_20270305', originalStartTime: { date: '2027-03-05' }, start: { date: '2027-03-05' } }]
};
var Calendar = { Events: {
  insert: function (res, cal) {
    calls.push(['insert', res, cal]);
    if (cal === 'nope') throw new Error('Not Found');
    return { id: 'new1', iCalUID: 'new1@google.com' }; },
  list: function (cal, a) { calls.push(['list', cal, a]); return { items: EVENTS[a.iCalUID] || [] }; },
  instances: function (cal, id, a) {
    calls.push(['instances', cal, id, a]);
    if (a.originalStart && id === 'rec') throw new Error('Invalid value');
    return { items: INSTANCES[id] || [] }; },
  patch: function (res, cal, id) { calls.push(['patch', res, cal, id]); },
  remove: function (cal, id) { calls.push(['remove', cal, id]); } } };
function w(p) { var n = calls.length; var r = doGet({ parameter: p }).text; return [r, calls.slice(n)]; }
var C = 'me@example.com';
var out = {
  task: w({ action: 'createtask', list: '@default', title: 'Esame', due: '2027-03-05' }),
  taskNoTitle: w({ action: 'createtask', list: '@default', title: '', due: '2027-03-05' }),
  taskBadDate: w({ action: 'createtask', title: 'X', due: '5/3/2027' }),
  ev: w({ action: 'createevent', cal: '', title: 'Cena', start: '2027-03-03T18:00:00Z', end: '2027-03-03T19:00:00Z' }),
  evAllDay: w({ action: 'createevent', cal: C, title: 'Gita', date: '2027-03-04', days: '2' }),
  evBackwards: w({ action: 'createevent', title: 'X', start: '2027-03-03T19:00:00Z', end: '2027-03-03T18:00:00Z' }),
  evNoTime: w({ action: 'createevent', title: 'X' }),
  evNoCal: w({ action: 'createevent', cal: 'nope', title: 'X', start: '2027-03-03T18:00:00Z', end: '2027-03-03T19:00:00Z' }),
  editTask: w({ action: 'edittask', list: 'L1', task: 't1', title: 'Nuovo', due: '2027-03-06' }),
  delTask: w({ action: 'deletetask', list: 'L1', task: 't1' }),
  delTaskMissing: w({ action: 'deletetask', list: 'L1', task: 'missing' }),
  delImported: w({ action: 'deleteevent', cal: C, uid: 'CSVConvert123', scope: 'one' }),
  delOcc: w({ action: 'deleteevent', cal: C, uid: 'rec@google.com', orig: '2027-03-04T09:00:00Z', scope: 'one' }),
  delAll: w({ action: 'deleteevent', cal: C, uid: 'rec@google.com', orig: '2027-03-04T09:00:00Z', scope: 'all' }),
  editOcc: w({ action: 'editevent', cal: C, uid: 'rec@google.com', orig: '2027-03-03T09:00:00Z', title: 'Daily',
               start: '2027-03-03T09:30:00Z', end: '2027-03-03T10:00:00Z' }),
  moveDay: w({ action: 'moveevent', cal: C, uid: 'day@google.com', orig: '2027-03-05', date: '2027-03-06', days: '1' }),
  moveOne: w({ action: 'moveevent', cal: C, uid: 'abc@google.com', start: '2027-03-05T10:00:00Z', end: '2027-03-05T11:00:00Z' }),
  missing: w({ action: 'deleteevent', cal: C, uid: 'gone@google.com', scope: 'one' }),
  noOcc: w({ action: 'deleteevent', cal: C, uid: 'rec@google.com', orig: '2027-03-09T09:00:00Z', scope: 'one' })
};
TOKEN = 's3cret';
out.badToken = w({ action: 'deletetask', list: 'L1', task: 't1', token: 'wrong' });
out.noToken = w({ action: 'complete', list: 'L1', task: 't1' });
out.goodToken = w({ action: 'deletetask', list: 'L1', task: 't1', token: 's3cret' });
process.stdout.write(JSON.stringify(out));
"""
    res = subprocess.run([node, '-'], input=harness, capture_output=True, encoding='utf-8')
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out['task'] == ['OK T1', [['tinsert', {'title': 'Esame', 'due': '2027-03-05T00:00:00.000Z'}, '@default']]], out['task']
    assert out['taskNoTitle'] == ['ERROR bad title', []] and out['taskBadDate'] == ['ERROR bad date', []]
    assert out['ev'] == ['OK new1@google.com', [['insert', {'summary': 'Cena', 'start': {'dateTime': '2027-03-03T18:00:00Z'},
                                                            'end': {'dateTime': '2027-03-03T19:00:00Z'}}, 'primary']]], out['ev']
    assert out['evAllDay'][1] == [['insert', {'summary': 'Gita', 'start': {'date': '2027-03-04'},
                                              'end': {'date': '2027-03-06'}}, 'me@example.com']], out['evAllDay']
    assert out['evBackwards'] == ['ERROR end before start', []] and out['evNoTime'] == ['ERROR bad time', []]
    assert out['evNoCal'][0] == 'ERROR calendar not found'
    assert out['editTask'] == ['OK', [['tpatch', {'title': 'Nuovo', 'due': '2027-03-06T00:00:00.000Z'}, 'L1', 't1']]]
    assert out['delTask'] == ['OK', [['tremove', 'L1', 't1']]] and out['delTaskMissing'][0] == 'ERROR Not Found'
    # Found by iCal UID, whatever Google's own id is
    assert out['delImported'][0] == 'OK' and out['delImported'][1][-1] == ['remove', 'me@example.com', 'imp1']
    assert out['delImported'][1][0] == ['list', 'me@example.com', {'iCalUID': 'CSVConvert123', 'showDeleted': False, 'maxResults': 5}]
    # One occurrence: matched by its original start (here the API refuses originalStart: a search)
    assert out['delOcc'][0] == 'OK' and out['delOcc'][1][-1] == ['remove', 'me@example.com', 'rec_20270304T090000Z'], out['delOcc']
    assert out['delAll'][0] == 'OK' and out['delAll'][1][-1] == ['remove', 'me@example.com', 'rec'], out['delAll']
    assert out['editOcc'][0] == 'OK' and out['editOcc'][1][-1] == [
        'patch', {'summary': 'Daily', 'start': {'dateTime': '2027-03-03T09:30:00Z'}, 'end': {'dateTime': '2027-03-03T10:00:00Z'}},
        'me@example.com', 'rec_20270303T090000Z'], out['editOcc']
    assert out['moveDay'][0] == 'OK' and out['moveDay'][1][-1] == [
        'patch', {'start': {'date': '2027-03-06'}, 'end': {'date': '2027-03-07'}}, 'me@example.com', 'dayrec_20270305'], out['moveDay']
    assert out['moveDay'][1][1][3] == {'originalStart': '2027-03-05', 'showDeleted': False}
    assert out['moveOne'][1][-1] == ['patch', {'start': {'dateTime': '2027-03-05T10:00:00Z'},
                                               'end': {'dateTime': '2027-03-05T11:00:00Z'}}, 'me@example.com', 'abc']
    assert out['missing'] == ['ERROR event not found', [['list', 'me@example.com',
                                                         {'iCalUID': 'gone@google.com', 'showDeleted': False, 'maxResults': 5}]]]
    assert out['noOcc'][0] == 'ERROR occurrence not found', out['noOcc']
    assert out['badToken'] == ['ERROR bad token', []] and out['noToken'] == ['ERROR bad token', []]
    assert out['goodToken'] == ['OK', [['tremove', 'L1', 't1']]]


# ---------------------------------------------------------------------------
# Dragging an event to another time or day
# ---------------------------------------------------------------------------
def slot_of(sk, clock):
    """Strip index of a time like '10:45' (08:00 is the first visible hour)."""
    h, mi = (int(x) for x in clock.split(':'))
    return (h * 60 + mi - 8 * 60) // 15 + 1


def test_drag_event_actions_and_click():
    sk = edit_skin(IcalUrl2=HOLIDAY_URL)
    try:
        m, g = sk.mock, sk.g
        i = event_meter(sk, 'Lezione')
        assert m.opt('EvBg%d' % i, 'LeftMouseDownAction') == '[!CommandMeasure MeasureScript "DragEvent(%d, $MouseY$+0, $MouseX$+0)"]' % i
        assert m.opt('EvT%d' % i, 'LeftMouseDownAction') == '[!CommandMeasure MeasureScript "DragEvent(%d, $MouseY$+5, $MouseX$+8)"]' % i
        for meter in ('EvBg%d' % i, 'EvT%d' % i):
            assert m.opt(meter, 'LeftMouseUpAction') == '' and m.opt(meter, 'MouseActionCursorName') == 'SizeAll'
        # Read-only events keep their click and the harmless press
        j = event_meter(sk, 'Invito')
        assert m.opt('EvBg%d' % j, 'LeftMouseDownAction') == NO_DRAG
        assert m.opt('EvBg%d' % j, 'LeftMouseUpAction').startswith('["https://')
        assert m.opt('EvBg%d' % j, 'MouseActionCursorName') == 'Hand'
        assert 'Drag' not in sk.tip('EvBg%d' % j)
        # The strips: one per 15 minutes of the visible hours, placed by the layout
        ys = hour_y(sk)
        assert int(m.opt('DragSlot1', 'Y')) == ys['08:00'] and int(m.opt('DragSlot5', 'Y')) == ys['09:00']
        assert m.opt('DragSlot48', 'H') is not None and m.opt('DragSlot49', 'H') is None
        assert not any(m.shown('DragSlot%d' % k) for k in range(1, 97))
        # A click: pressed and released where it was
        start = slot_of(sk, clock_of(utc(2027, 3, 3, 10)))
        g.DragEvent(i, 10)
        assert m.shown('DragArea') and m.shown('DragSlot1') and m.shown('DragSlot48')
        assert m.opt('DragSlot1', 'X') == str(int(64 + 2 * DAY_W + 0.5))
        m.bangs.clear()
        g.DragSlot(start)
        g.DragSlotDrop(start)
        assert ['["%s"]' % eid_link('abc123')] in m.bangs, m.bangs
        assert not task_params(sk) and not any(m.shown(d) for d in DRAG_METERS + ['DragSlot1'])
        sk.check_clean()
    finally:
        sk.close()


def test_drag_event_to_another_time_and_day():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        i = event_meter(sk, 'Lezione')                # Wednesday, one hour
        s0 = clock_of(utc(2027, 3, 3, 10))
        h0 = int(s0[:2])
        shape = m.opt('EvBg%d' % i, 'Shape')
        g.DragEvent(i, 0)                             # grabbed at its top
        g.DragOver(4)                                 # Friday: the strips move there
        assert m.opt('DragSlot1', 'X') == str(int(64 + 4 * DAY_W + 0.5))
        k = slot_of(sk, '%02d:45' % (h0 + 1))
        g.DragSlot(k)
        assert m.shown('DragPrev') and m.opt('DragPrev', 'X') == str(int(64 + 4 * DAY_W + 0.5) + 4)
        assert m.opt('DragPrevTx', 'Text').startswith('%02d:45 - %02d:45' % (h0 + 1, h0 + 2)), m.opt('DragPrevTx', 'Text')
        assert m.opt('TbSync', 'Text') == 'Move to Fri 5, %02d:45' % (h0 + 1)
        assert m.opt('EvBg%d' % i, 'Shape') != shape        # the event fades
        ys = hour_y(sk)
        assert abs(int(m.opt('DragPrev', 'Y')) - (ys['%02d:00' % (h0 + 1)] + (ys['%02d:00' % (h0 + 2)] - ys['%02d:00' % (h0 + 1)]) * 3 / 4)) <= 2
        g.DragSlotDrop(k)
        assert task_params(sk) == ['-s -f -L -m 30 ' + SCRIPT_URL + '?action=moveevent&cal=me%40example.com'
                                   '&uid=abc123%40google.com&start=' + enc(utc_of_local(2027, 3, 5, h0 + 1, 45))
                                   + '&end=' + enc(utc_of_local(2027, 3, 5, h0 + 2, 45))], task_params(sk)
        assert list(event_meters(sk, 'Lezione')) == [4] and not m.shown('DragPrev')
        assert 'Move to' not in m.opt('TbSync', 'Text')
        # Saved: it stays there while Google's feed still has the old time
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        g.Reload(1)
        assert list(event_meters(sk, 'Lezione')) == [4]
        # Moved again, Google refuses: back to Friday (the saved move)
        i = event_meters(sk, 'Lezione')[4]
        g.DragEvent(i, 0)
        g.DragOver(1)
        g.DragSlot(slot_of(sk, '09:00'))
        g.DragSlotDrop(slot_of(sk, '09:00'))
        assert list(event_meters(sk, 'Lezione')) == [1]
        m.measure_values['MeasureTaskAction'] = 'ERROR Forbidden'
        g.TaskResult()
        assert list(event_meters(sk, 'Lezione')) == [4], event_meters(sk, 'Lezione')
        sk.check_clean()
    finally:
        sk.close()


def test_drag_event_small_slip_is_a_click():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        i = event_meter(sk, 'Lezione')                # Wednesday, column 2
        top, left = int(m.opt('EvBg%d' % i, 'Y')), int(m.opt('EvBg%d' % i, 'X'))

        def slot_y(k):
            return int(m.opt('DragSlot%d' % k, 'Y'))
        start = slot_of(sk, clock_of(utc(2027, 3, 3, 10)))
        h0 = int(clock_of(utc(2027, 3, 3, 10))[:2])
        # Pressed one pixel above the next strip: slipping over its edge is not a move
        edge = slot_y(start + 1)
        g.DragEvent(i, edge - 1 - top, 20)
        g.DragSlot(start + 1)
        assert not m.shown('DragPrev') and 'Move to' not in m.opt('TbSync', 'Text')
        m.bangs.clear()
        g.DragSlotDrop(start + 1, 20, 2)              # released 3 px lower: a click
        assert ['["%s"]' % eid_link('abc123')] in m.bangs and not task_params(sk)
        # 6 px lower is a move (15 minutes)
        g.DragEvent(i, edge - 1 - top, 20)
        g.DragSlotDrop(start + 1, 20, 5)
        assert 'moveevent' in task_params(sk)[-1] and 'start=' + enc(utc_of_local(2027, 3, 3, h0, 15)) in task_params(sk)[-1]
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        # Pressed 3 px from the column's right edge: just across it is still home...
        i = event_meter(sk, 'Lezione')
        top, left = int(m.opt('EvBg%d' % i, 'Y')), int(m.opt('EvBg%d' % i, 'X'))
        k = slot_of(sk, '%02d:15' % h0)
        col_edge = int(m.opt('DragZone3', 'X'))
        g.DragEvent(i, slot_y(k) + 4 - top, col_edge - 3 - left)
        g.DragOver(3)
        g.DragSlot(k)
        assert not m.shown('DragPrev')
        m.bangs.clear()
        g.DragSlotDrop(k, 1, 4)                       # 4 px right: a click
        assert not task_params(sk) and any(b[0].startswith('["https://calendar.google.com') for b in m.bangs)
        # ...7 px across moves it to Thursday at the same time
        g.DragEvent(i, slot_y(k) + 4 - top, col_edge - 3 - left)
        g.DragOver(3)
        g.DragSlotDrop(k, 4, 4)
        assert 'start=' + enc(utc_of_local(2027, 3, 4, h0, 15)) in task_params(sk)[-1], task_params(sk)[-1]
        sk.check_clean()
    finally:
        sk.close()


def test_drag_event_grab_clamp_and_cancel():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        i = event_meters(sk, 'Daily')[2]              # 30 minutes on Wednesday
        h = int(m.opt('EvBg%d' % i, 'H'))
        hour = (hour_y(sk)['10:00'] - hour_y(sk)['09:00'])
        # Grabbed 15 minutes into it (the lower half): the slot under the cursor is its second quarter
        g.DragEvent(i, round(hour / 4) + 2)
        assert h > 0
        k = slot_of(sk, '14:00')
        g.DragSlot(k)
        assert m.opt('DragPrevTx', 'Text').startswith('13:45 - 14:15'), m.opt('DragPrevTx', 'Text')
        # Never before 00:00 (the first strip, grabbed lower) nor after 24:00
        g.DragSlot(1)
        assert m.opt('DragPrevTx', 'Text').startswith('07:45 - 08:15'), m.opt('DragPrevTx', 'Text')
        # Back home: nothing to save; a right click cancels
        g.DragCancel(1)
        g.DragCancel()
        assert not m.shown('DragPrev') and not any(m.shown('DragSlot%d' % k) for k in range(1, 97))
        assert not task_params(sk) and sorted(event_meters(sk, 'Daily')) == [0, 1, 2, 3, 4]
        # Released on the day header (a zone, not a strip): back where it was
        g.DragEvent(i, 0)
        g.DragSlot(slot_of(sk, '12:00'))
        g.DragDrop(2)
        assert not task_params(sk) and not m.shown('DragArea')
        # One occurrence of a recurring event: only that one moves, with its original start
        g.DragEvent(i, 0)
        g.DragSlot(slot_of(sk, '12:00'))
        g.DragSlotDrop(slot_of(sk, '12:00'))
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL + '?action=moveevent&cal=me%40example.com'
                                       '&uid=rec%40google.com&orig=2027-03-03T09%3A00%3A00Z'
                                       '&start=' + enc(utc_of_local(2027, 3, 3, 12)) + '&end=' + enc(utc_of_local(2027, 3, 3, 12, 30)))
        ys = {c: int(m.opt('EvBg%d' % j, 'Y')) for c, j in event_meters(sk, 'Daily').items()}
        assert ys[2] > ys[1] and ys[0] == ys[1] == ys[3] == ys[4], ys
        # Late in the day: the end stops at 24:00
        g.ScrollToHour(12)
        assert int(m.opt('DragSlot1', 'Y')) == hour_y(sk)['12:00']
        g.DragEvent(event_meters(sk, 'Daily')[2], 0)
        g.DragSlot(48)                                # 23:45
        assert m.opt('DragPrevTx', 'Text').startswith('23:30 - 24:00'), m.opt('DragPrevTx', 'Text')
        g.DragCancel()
        sk.check_clean()
    finally:
        sk.close()
    # A DST day: 10:00 local on the last Sunday of March is UTC+2 in Europe
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        g.ShiftWeek(4)                                # 29 Mar - 4 Apr 2027... DST began on 28 Mar
        g.ShiftWeek(-1)                               # 22 - 28 Mar: Sunday 28 is the change
        ics = EDIT_ICS.replace('END:VCALENDAR\r\n', 'BEGIN:VEVENT\r\nUID:dst@google.com\r\nDTSTART:20270327T090000Z\r\n'
                               'DTEND:20270327T100000Z\r\nSUMMARY:Sabato\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n')
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(ics)
        g.Reload(1)
        i = event_meter(sk, 'Sabato')
        h0 = int(clock_of(utc(2027, 3, 27, 9))[:2])
        g.DragEvent(i, 0)
        g.DragOver(6)
        g.DragSlot(slot_of(sk, '%02d:00' % h0))
        g.DragSlotDrop(slot_of(sk, '%02d:00' % h0))
        assert task_params(sk)[-1].endswith('&start=' + enc(utc_of_local(2027, 3, 28, h0)) + '&end='
                                            + enc(utc_of_local(2027, 3, 28, h0 + 1))), task_params(sk)[-1]
        sk.check_clean()
    finally:
        sk.close()


def test_drag_all_day_event_and_month_lines():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        # An all-day event over two days: a chip per day; dragged by its second day, it moves as much
        chips = [j for j in range(1, 71) if m.shown('ADTx%d' % j) and m.opt('ADTx%d' % j, 'Text') == 'Gita']
        assert [chip_col(sk, j) for j in chips] == [3, 4]
        j = chips[1]
        assert m.opt('ADBg%d' % j, 'LeftMouseDownAction') == '[!CommandMeasure MeasureScript "DragStart(%d)"]' % j
        g.DragStart(j)
        g.DragOver(6)
        g.DragDrop(6)
        assert task_params(sk)[-1].endswith('?action=moveevent&cal=me%40example.com&uid=trip%40google.com&date=2027-03-06&days=2')
        assert sorted(chip_col(sk, k) for k in range(1, 71) if m.shown('ADTx%d' % k) and m.opt('ADTx%d' % k, 'Text') == 'Gita') == [5, 6]
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        # Month view: a timed line to another day keeps its time
        g.SetView('month')
        line = [l for l in month_lines(sk) if l[1].endswith('Lezione')][0]
        k = int(line[2][3:])
        assert m.opt(line[2], 'LeftMouseDownAction') == '[!CommandMeasure MeasureScript "DragStart(%d)"]' % k
        assert sk.tip(line[2]).endswith('#CRLF#Drag: move it to another day')
        g.DragStart(k)
        g.DragOver(line[0] - 1 + 7)                   # a week later
        g.DragDrop(line[0] - 1 + 7)
        assert task_params(sk)[-1].endswith('&uid=abc123%40google.com&start=2027-03-10T10%3A00%3A00Z&end=2027-03-10T11%3A00%3A00Z'), task_params(sk)[-1]
        assert [l[0] for l in month_lines(sk) if l[1].endswith('Lezione')] == [line[0] + 7]
        # Read-only events cannot be dragged in the month view either
        inv = [l for l in month_lines(sk) if l[1].endswith('Invito')][0]
        assert m.opt(inv[2], 'LeftMouseDownAction') == NO_DRAG
        sk.check_clean()
    finally:
        sk.close()


def test_google_script_moveevent_errors():
    node = shutil.which('node')
    if not node:
        print('      (skipped: node not installed)')
        return
    import json
    import subprocess
    script = open(os.path.join(ROOT, 'tools', 'GoogleTasksFeed.gs'), encoding='utf-8').read()
    harness = script + r"""
var PropertiesService = { getScriptProperties: function () { return { getProperty: function () { return null; } }; } };
var ContentService = { createTextOutput: function (s) { return { text: s }; } };
var Calendar = { Events: {
  list: function (cal, a) { return { items: a.iCalUID === 'x@google.com' ? [{ id: 'x' }] : [] }; },
  patch: function (res, cal, id) { if (cal === 'ro@example.com') throw new Error('Forbidden'); } } };
function w(p) { p.action = 'moveevent'; return doGet({ parameter: p }).text; }
process.stdout.write(JSON.stringify([
  w({ cal: 'me@example.com', uid: 'x@google.com', start: '2027-03-05T10:00:00Z', end: '2027-03-05T11:00:00Z' }),
  w({ cal: 'ro@example.com', uid: 'x@google.com', start: '2027-03-05T10:00:00Z', end: '2027-03-05T11:00:00Z' }),
  w({ cal: 'me@example.com', uid: 'y@google.com', start: '2027-03-05T10:00:00Z', end: '2027-03-05T11:00:00Z' }),
  w({ cal: 'me@example.com', uid: 'x@google.com', start: '2027-03-05 10:00', end: '2027-03-05T11:00:00Z' }),
  w({ cal: 'me@example.com', uid: 'x@google.com', date: '2027-03-05', days: '0' }),
  w({ cal: 'me@example.com' })
]));
"""
    res = subprocess.run([node, '-'], input=harness, capture_output=True, encoding='utf-8')
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout) == ['OK', 'ERROR Forbidden', 'ERROR event not found', 'ERROR bad time',
                                      'ERROR bad date', 'ERROR missing uid'], res.stdout


# ---------------------------------------------------------------------------
# Task lists, details; places, descriptions, repeats, calendars (Tasks script 2)
# ---------------------------------------------------------------------------
ARROW = ' \u25be'  # after the choice of a picker


def set_feed(sk, feed, text):
    # A new download of feed (its .ics text), as WebParser would finish it
    open(os.path.join(sk.dir, 'DownloadFile', 'calendar%d.ics' % feed), 'w', encoding='utf-8', newline='').write(text)
    sk.g.Reload(feed)


def answer(sk, out):
    # The Tasks script answers the request being sent ("OK ...", "ERROR ...")
    sk.mock.measure_values['MeasureTaskAction'] = out
    sk.g.TaskResult()


def test_old_script_hides_the_new_fields():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        g.CreateAllDay(4)
        texts = card_texts(sk)
        assert 'My Tasks' in texts and 'Add details' not in texts, texts
        assert any(t.startswith('For lists, details, places and repeats, update the') for t in texts), texts
        g.CreateType('event')
        assert 'Add location' not in card_texts(sk) and 'Does not repeat' + ARROW not in card_texts(sk)
        g.CardClose()
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Mia riunione'))
        g.ItemEdit()
        assert 'Add location' not in card_texts(sk) and 'All day' not in card_texts(sk)
        sk.check_clean()
    finally:
        sk.close()


def test_task_lists_details_and_moves():
    sk = edit_skin(tasks='tasks_v2.ics')
    try:
        m, g = sk.mock, sk.g
        v2 = open(os.path.join(FIXTURES, 'tasks_v2.ics'), encoding='utf-8').read()
        # Details: its list and its notes
        texts = open_card(sk, 'ADBg%d' % task_chip(sk))
        assert texts[1] == 'Wed 3 Mar#CRLF#Task · Le mie attività' and 'capitolo 4#CRLF#esercizi' in texts, texts
        g.CardClose()

        # A new task: its list (the default one first) and details
        g.CreateAllDay(4)
        texts = card_texts(sk)
        assert 'Add details' in texts and 'Le mie attività' + ARROW in texts, texts
        assert not any('update the' in t for t in texts)
        el = card_el(sk, 'Le mie attività' + ARROW)
        assert sk.tip(el) == 'Click: choose - Wheel: change'
        press(sk)
        run_action(sk, m.opt(el, 'LeftMouseUpAction'))
        texts = card_texts(sk)
        assert texts[:4] == ['Task list', 'Le mie attività', 'Analisi Matematica 1 - 1° Parziale', 'Sport, palestra'], texts
        assert 'Cancel' in texts and m.opt(card_el(sk, 'Le mie attività'), 'FontColor') == '4,30,73,255'
        run_action(sk, m.opt(card_el(sk, 'Sport, palestra'), 'LeftMouseUpAction'))
        assert 'Sport, palestra' + ARROW in card_texts(sk)
        assert m.bangs.count(['!CommandMeasure', 'MeasureCreateInput', 'ExecuteBatch 1']) >= 2  # title again
        run_action(sk, m.opt(card_el(sk, 'Sport, palestra' + ARROW), 'MouseScrollUpAction'))  # the wheel
        assert 'Analisi Matematica 1 - 1° Parziale' + ARROW in card_texts(sk)
        # Details: a smaller box, two lines tall; Shift+Enter lines arrive as CR LF
        press(sk)
        run_action(sk, m.opt(card_el(sk, 'Add details'), 'LeftMouseUpAction'))
        assert m.opt('MeasureCreateInput', 'FontSize') == '9' and m.opt('MeasureCreateInput', 'DefaultValue') == ''
        assert m.opt('MeasureCreateInput', 'H') == '44' and m.opt('MeasureCreateInput', 'InputLimit') == '1500'
        assert 'Enter: done - Shift+Enter: new line' in card_texts(sk)
        m.vars['CreateTitle'] = ' riga 1\r\nriga \\"2\\" '      # Rainmeter gives a typed " as \"
        g.CreateSubmit()
        assert 'riga 1 riga "2"' in card_texts(sk) and 'Add details' not in card_texts(sk)
        g.CardTitle()
        assert m.opt('MeasureCreateInput', 'FontSize') == '13' and m.opt('MeasureCreateInput', 'InputLimit') == '500'
        m.vars['CreateTitle'] = 'Consegna'
        g.CreateSubmit()
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL + '?action=createtask&list=L2&title=Consegna'
                                       '&due=2027-03-05&notes=riga%201%0Ariga%20%222%22'), task_params(sk)[-1]
        assert chip_col(sk, sk.all_day()['○ Consegna']) == 4
        answer(sk, 'OK newtask1')

        # Edit a task: new details and another list; details show the list at once
        open_card(sk, 'ADBg%d' % task_chip(sk))
        g.ItemEdit()
        texts = card_texts(sk)
        assert 'capitolo 4 esercizi' in texts and 'Le mie attività' + ARROW in texts, texts
        g.CardCycle('list', 2)
        assert 'Sport, palestra' + ARROW in card_texts(sk)
        press(sk)
        g.CardField('notes')
        assert m.opt('MeasureCreateInput', 'DefaultValue') == 'capitolo 4\r\nesercizi'
        m.vars['CreateTitle'] = 'capitolo 4\r\nesercizi'            # Enter without changes
        g.CreateSubmit()
        g.CardField('notes')
        m.vars['CreateTitle'] = 'capitolo 5'
        g.CreateSubmit()
        n = len(task_params(sk))
        g.ItemSave()
        assert task_params(sk)[n:] == ['-s -f -L -m 30 ' + SCRIPT_URL + '?action=edittask&list=L1&task=t-open'
                                       '&notes=capitolo%205'], task_params(sk)[n:]
        texts = open_card(sk, 'ADBg%d' % task_chip(sk))
        assert texts[1] == 'Wed 3 Mar#CRLF#Task · Sport, palestra' and 'capitolo 5' in texts, texts
        g.CardClose()
        answer(sk, 'OK')
        # then the move to the other list; Google gives it a new id there
        assert task_params(sk)[-1] == '-s -f -L -m 30 ' + SCRIPT_URL + '?action=movetask&list=L1&task=t-open&tolist=L3'
        answer(sk, 'OK t-new')
        # a change after the move goes to the task where it is now
        g.ToggleTask(task_chip(sk))
        assert task_params(sk)[-1] == '-s -f -L -m 30 ' + SCRIPT_URL + '?action=complete&list=L3&task=t-new'
        answer(sk, 'OK')
        assert sk.all_day().get('✓ Simulazione Tema di Esame')
        # A download that started before Google saved it (the old task) does not undo it
        set_feed(sk, 3, v2.replace('DTSTAMP:20270301T080000Z', 'DTSTAMP:20270301T090000Z'))
        assert '✓ Simulazione Tema di Esame' in sk.all_day()
        texts = open_card(sk, 'ADBg%d' % task_chip(sk, '✓ Simulazione'))
        assert texts[1] == 'Wed 3 Mar#CRLF#Task completed · Sport, palestra', texts
        g.CardClose()
        # The feed has it in the new list, with its new id: shown once
        moved = v2.replace('UID:t-open@', 'UID:t-new@').replace('X-WC-TASKID:t-open', 'X-WC-TASKID:t-new') \
                  .replace('X-WC-TASKLIST:L1', 'X-WC-TASKLIST:L3').replace('X-WC-TASK:NEEDS-ACTION\nX-WC-TASKLIST:L3\nX-WC-TASKID:t-new',
                                                                          'X-WC-TASK:COMPLETED\nX-WC-TASKLIST:L3\nX-WC-TASKID:t-new') \
                  .replace('DESCRIPTION:capitolo 4\\nesercizi', 'DESCRIPTION:capitolo 5')
        assert 'X-WC-TASK:COMPLETED' in moved
        set_feed(sk, 3, moved)
        assert [k for k in sk.all_day() if 'Simulazione' in k] == ['✓ Simulazione Tema di Esame'], sk.all_day()
        assert not g._WC.edit.card
        sk.check_clean()

        # Google refuses a move (a repeating task): the list goes back, the toolbar says why
        open_card(sk, 'ADBg%d' % task_chip(sk, '○ Ritirare'))
        g.ItemEdit()
        g.CardCycle('list', -1)
        press(sk)
        g.ItemSave()
        assert task_params(sk)[-1].endswith('?action=movetask&list=L3&task=t-sport&tolist=L2')
        answer(sk, 'ERROR Recurrent tasks cannot currently be moved between lists')
        assert m.opt('TbSync', 'Text').endswith('task not saved') and 'Recurrent tasks' in sk.tip('TbSync')
        texts = open_card(sk, 'ADBg%d' % task_chip(sk, '○ Ritirare'))
        assert texts[1] == 'Thu 4 Mar#CRLF#Task · Sport, palestra', texts
        g.CardClose()
        # A change Google saved but the feed never shows ends after 10 minutes
        open_card(sk, 'ADBg%d' % task_chip(sk, '○ Ritirare'))
        g.ItemEdit()
        m.vars['CreateTitle'] = 'Ritirare il pacco'
        g.CreateSubmit()
        answer(sk, 'OK')
        set_feed(sk, 3, moved.replace('DTSTAMP:20270301T080000Z', 'DTSTAMP:20270301T100000Z'))
        assert '○ Ritirare il pacco' in sk.all_day()
        sk.at(2027, 3, 3, 8, 11)
        set_feed(sk, 3, moved)
        assert '○ Ritirare oggetti' in sk.all_day()
        sk.check_clean()
    finally:
        sk.close()


FAMILY_URL = 'https://calendar.google.com/calendar/ical/family123%40group.calendar.google.com/private-y/basic.ics'
FAMILY_ICS = 'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nX-WR-CALNAME:Famiglia\r\nEND:VCALENDAR\r\n'


def test_event_place_description_repeat_and_calendar():
    sk = edit_skin(tasks='tasks_v2.ics', IcalUrl2=FAMILY_URL)
    try:
        m, g = sk.mock, sk.g
        set_feed(sk, 2, FAMILY_ICS)
        g.CreateAt(2, zone_y(sk, 2, '16:00'))
        texts = card_texts(sk)
        for t in ('Does not repeat' + ARROW, 'Add location', 'Add description', 'me@example.com' + ARROW, 'More options'):
            assert t in texts, (t, texts)
        press(sk)
        g.CardMenu('repeat')
        texts = card_texts(sk)
        assert texts[:7] == ['Repeat', 'Does not repeat', 'Every day', 'Every weekday (Monday to Friday)',
                             'Weekly on Wednesday', 'Monthly on day 3', 'Annually on March 3'], texts
        g.CardPick(4)
        assert 'Weekly on Wednesday' + ARROW in card_texts(sk)
        press(sk)
        g.CardField('loc')
        assert m.opt('MeasureCreateInput', 'H') == '24'           # one line for a place
        m.vars['CreateTitle'] = 'Aula 3'
        g.CreateSubmit()
        g.CardField('desc')
        assert m.opt('MeasureCreateInput', 'H') == '44'
        assert 'Enter: done - Shift+Enter: new line' in card_texts(sk)
        m.vars['CreateTitle'] = 'Portare il libro'
        g.CreateSubmit()
        g.CardMenu('cal')
        assert card_texts(sk)[:3] == ['Calendar', 'me@example.com', 'Famiglia'], card_texts(sk)
        g.CardPick(2)
        assert 'Famiglia' + ARROW in card_texts(sk) and 'Aula 3' in card_texts(sk) and 'Portare il libro' in card_texts(sk)
        assert 'Fill Color 11,128,67,255' in m.opt('CrDraft', 'Shape')        # the color of slot 2
        press(sk)
        g.CardTitle()
        m.vars['CreateTitle'] = 'Lezione nuova'
        g.CreateSubmit()
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL + '?action=createevent'
                                       '&cal=family123%40group.calendar.google.com&title=Lezione%20nuova'
                                       '&start=' + enc(utc_of_local(2027, 3, 3, 16)) + '&end=' + enc(utc_of_local(2027, 3, 3, 17))
                                       + '&location=Aula%203&desc=Portare%20il%20libro&rrule=FREQ%3DWEEKLY'), task_params(sk)[-1]
        # shown at once, every week, with its place
        assert sorted(event_meters(sk, 'Lezione nuova')) == [2]
        assert 'Aula 3' in sk.tip('EvBg%d' % event_meters(sk, 'Lezione nuova')[2])
        g.ShiftWeek(1)
        assert sorted(event_meters(sk, 'Lezione nuova')) == [2]
        g.ShiftWeek(-1)
        answer(sk, 'OK new1@google.com')
        # "More options" takes them to Google Calendar's editor
        g.CreateAt(3, zone_y(sk, 3, '15:00'))
        press(sk)
        g.CardField('loc')
        m.vars['CreateTitle'] = 'Via Roma 1'
        g.CreateSubmit()
        g.CardCycle('repeat', 1)
        m.bangs.clear()
        g.CreateMore()
        url = [b[0] for b in m.bangs if b[0].startswith('["https://')][0]
        assert url.endswith('&location=Via%20Roma%201&recur=RRULE%3AFREQ%3DDAILY"]'), url
        # All day, without a repeat
        g.CreateAllDay(1)
        press(sk)
        g.CreateType('event')
        m.vars['CreateTitle'] = 'Gita'
        g.CreateSubmit()
        assert task_params(sk)[-1].endswith('?action=createevent&cal=&title=Gita&date=2027-03-02&days=1'), task_params(sk)[-1]
        sk.check_clean()
    finally:
        sk.close()


def test_edit_repeat_and_calendar_of_an_event():
    def changes(sk):
        return sk.lua.eval('next(_WC.edit.changes)')

    sk = edit_skin(tasks='tasks_v3.ics', IcalUrl2=FAMILY_URL)
    try:
        m, g = sk.mock, sk.g
        set_feed(sk, 2, FAMILY_ICS)
        # An event that does not repeat: every week from now on
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        g.ItemEdit()
        texts = card_texts(sk)
        assert 'Does not repeat' + ARROW in texts and 'me@example.com' + ARROW in texts, texts
        assert texts.index('Does not repeat' + ARROW) < texts.index('me@example.com' + ARROW)
        press(sk)
        g.CardMenu('repeat')
        assert card_texts(sk)[:5] == ['Repeat', 'Does not repeat', 'Every day', 'Every weekday (Monday to Friday)',
                                      'Weekly on Wednesday'], card_texts(sk)
        g.CardPick(4)
        g.ItemSave()
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL + '?action=editevent&cal=me%40example.com'
                                       '&uid=abc123%40google.com&rrule=FREQ%3DWEEKLY%3BBYDAY%3DWE'), task_params(sk)[-1]
        # shown at once every week, waiting for the calendar
        assert sorted(event_meters(sk, 'Lezione')) == [2]
        assert 'waiting for the calendar' in sk.tip('EvBg%d' % event_meter(sk, 'Lezione'))
        g.ShiftWeek(1)
        assert sorted(event_meters(sk, 'Lezione')) == [2]
        g.ShiftWeek(-1)
        answer(sk, 'OK')
        assert changes(sk) is not None
        # the feed has it: the change is dropped, the feed shows the event
        weekly = EDIT_ICS.replace('SUMMARY:Lezione\r\n', 'SUMMARY:Lezione\r\nRRULE:FREQ=WEEKLY;BYDAY=WE\r\n')
        set_feed(sk, 1, weekly)
        assert changes(sk) is None and sorted(event_meters(sk, 'Lezione')) == [2]
        # Another calendar: Famiglia, in its colour
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Mia riunione'))
        g.ItemEdit()
        press(sk)
        g.CardMenu('cal')
        assert card_texts(sk)[:3] == ['Calendar', 'me@example.com', 'Famiglia'], card_texts(sk)
        g.CardPick(2)
        assert 'Famiglia' + ARROW in card_texts(sk)
        g.ItemSave()
        assert task_params(sk)[-1].endswith('&uid=mine%40google.com&tocal=family123%40group.calendar.google.com'), task_params(sk)[-1]
        i = event_meter(sk, 'Mia riunione')
        assert len(event_meters(sk, 'Mia riunione')) == 1 and '11,128,67' in m.opt('EvBg%d' % i, 'Shape')
        answer(sk, 'OK')
        assert ['!CommandMeasure', 'MeasureICS2', 'Update'] in m.bangs
        mine = ('BEGIN:VEVENT\r\nUID:mine@google.com\r\nDTSTART:20270305T130000Z\r\nDTEND:20270305T140000Z\r\n'
                'SUMMARY:Mia riunione\r\nORGANIZER:mailto:me@example.com\r\nEND:VEVENT\r\n')
        assert mine in weekly
        set_feed(sk, 1, weekly.replace(mine, ''))
        assert changes(sk) is not None                    # not yet in Famiglia
        set_feed(sk, 2, FAMILY_ICS.replace('END:VCALENDAR', mine + 'END:VCALENDAR'))
        assert changes(sk) is None and len(event_meters(sk, 'Mia riunione')) == 1
        sk.check_clean()
    finally:
        sk.close()
    # A series: a new repeat or calendar is for all events
    sk = edit_skin(tasks='tasks_v3.ics', IcalUrl2=FAMILY_URL)
    try:
        m, g = sk.mock, sk.g
        set_feed(sk, 2, FAMILY_ICS)
        assert sorted(event_meters(sk, 'Daily')) == [0, 1, 2, 3, 4]
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[2])
        g.ItemEdit()
        press(sk)
        g.CardMenu('repeat')
        # (five times a day: a repeat the choices cannot make, kept as it is)
        assert card_texts(sk)[:4] == ['Repeat', 'Every day', 'Does not repeat', 'Every day'], card_texts(sk)
        g.CardPick(5)
        assert 'Weekly on Wednesday' + ARROW in card_texts(sk)
        g.ItemSave()
        texts = card_texts(sk)
        assert 'The repeat and the calendar change all events:' in texts and 'All events' in texts, texts
        assert 'This event' not in texts
        g.ItemSave('all')
        assert task_params(sk)[-1].endswith('&uid=rec%40google.com&orig=2027-03-03T09%3A00%3A00Z&scope=all'
                                            '&rrule=FREQ%3DWEEKLY%3BBYDAY%3DWE'), task_params(sk)[-1]
        # from the start of the series (Monday), then on Wednesdays
        assert sorted(event_meters(sk, 'Daily')) == [0, 2], event_meters(sk, 'Daily')
        answer(sk, 'ERROR Not allowed')                   # refused: as it was
        assert changes(sk) is None and sorted(event_meters(sk, 'Daily')) == [0, 1, 2, 3, 4]
        # no longer repeating: this occurrence alone
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[3])
        g.ItemEdit()
        press(sk)
        g.CardMenu('repeat')
        g.CardPick(2)
        g.ItemSave()
        g.ItemSave('all')
        assert task_params(sk)[-1].endswith('&scope=all&start=' + enc('2027-03-04T09:00:00Z') + '&end='
                                            + enc('2027-03-04T09:30:00Z') + '&rrule='), task_params(sk)[-1]
        assert sorted(event_meters(sk, 'Daily')) == [3], event_meters(sk, 'Daily')
        answer(sk, 'ERROR Not allowed')
        # Another day for this occurrence alone: repeat and calendar fixed, as they were
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[2])
        g.ItemEdit()
        press(sk)
        g.CardMenu('cal')
        g.CardPick(2)
        g.CreateAdjust('date', 1)
        texts = card_texts(sk)
        assert 'Every day' in texts and 'me@example.com' in texts and 'Famiglia' not in texts, texts
        assert 'Only this event will change' in texts
        assert m.opt(card_el(sk, 'Every day'), 'LeftMouseUpAction') != '[!CommandMeasure MeasureScript "CardMenu(\'repeat\')"]'
        g.ItemSave()
        assert 'tocal' not in task_params(sk)[-1] and 'scope' not in task_params(sk)[-1], task_params(sk)[-1]
        sk.check_clean()
    finally:
        sk.close()
    # An older script: the form says to update it
    sk = edit_skin(tasks='tasks_v2.ics')
    try:
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        sk.g.ItemEdit()
        texts = card_texts(sk)
        assert any('repeat and the calendar here, update the Tasks script' in t.replace('#CRLF#', ' ') for t in texts), texts
        assert not any(t.startswith('Does not repeat') for t in texts)
        sk.g.CardClose()
        sk.check_clean()
    finally:
        sk.close()


def test_place_suggestions():
    # While the place of an event is typed, the ZOrder helper looks for places (Places.txt
    # says which box) and gives them back in PlacesOut.txt (PlaceList): a list under the field
    sk = edit_skin(tasks='tasks_v2.ics')
    try:
        m, g = sk.mock, sk.g
        zdir = os.path.join(sk.dir, '@Resources', 'ZOrder')
        os.makedirs(zdir)
        places, out, typed = (os.path.join(zdir, f) for f in ('Places.txt', 'PlacesOut.txt', 'Typed.txt'))
        m.vars['CURRENTCONFIG'] = 'WeeklyCalendar'
        add_event(sk, 1, 'BEGIN:VEVENT\nUID:far1@google.com\nDTSTART:20270201T090000Z\nDTEND:20270201T100000Z\n'
                         'SUMMARY:Visita\nLOCATION:Via Manzoni\\, 10\\, 20121 Milano MI\\, Italy\nEND:VEVENT\n'
                         'BEGIN:VEVENT\nUID:far2@google.com\nDTSTART:20270202T090000Z\nDTEND:20270202T100000Z\n'
                         'SUMMARY:Gara\nLOCATION:Autodromo\\, 20900 Monza MB\\, Italy\nEND:VEVENT\n'
                         'BEGIN:VEVENT\nUID:far3@google.com\nDTSTART:20270203T090000Z\nDTEND:20270203T100000Z\n'
                         'SUMMARY:Cena\nLOCATION:Viale Luigi Majno\\, 12\\, 20129 Milano MI\\, Italy\nEND:VEVENT\n')
        g.Reload(1)

        def box():
            return sk.lua.eval('_WC.edit.box')

        def answer(n, rows):
            open(out, 'w', encoding='utf-8', newline='').write('WC %d\n' % n + '\n'.join('\t'.join(r) for r in rows))
            g.PlaceList(n)

        def shown_rows():
            return [(m.opt('PlRow%d' % k, 'Text'), m.opt('PlSub%d' % k, 'Text'))
                    for k in range(1, 6) if m.shown('PlRow%d' % k)]

        rows = [('Via Manzoni', 'Milan, Lombardy, Italy', 'Via Manzoni, 20121 Milan, Italy'),
                ('Via Manzoni', 'Rozzano, Milan, Italy', 'Via Manzoni, 20089 Rozzano, Italy'),
                ('Esselunga', 'Via Mercato, 1, Milan, Italy', 'Esselunga, Via Mercato, 1, 20121 Milan, Italy')]
        g.CreateAt(2, zone_y(sk, 2, '16:00'))
        assert not os.path.exists(places)                 # the title box: no places
        press(sk)
        g.CardField('loc')
        n = box().n
        # where to look first: the town most of the events' addresses are in
        assert open(places, encoding='utf-8').read() == 'WeeklyCalendar\n%d\nen\nMilano, Italy' % n
        answer(n, rows)
        assert m.shown('PlBox') and shown_rows() == [r[:2] for r in rows], shown_rows()
        # the field being typed has no tooltip: it would cover the list
        loc_field = [k for k in range(1, 21) if "CardField('loc')" in (m.opt('CrTx%d' % k, 'LeftMouseUpAction') or '')]
        assert len(loc_field) == 1 and sk.tip('CrTx%d' % loc_field[0]) == ''
        assert m.opt('PlFoot', 'Text') == '© OpenStreetMap contributors' and m.shown('PlFoot')
        # above the field when it does not fit under it (the skin is 800 high), inside the
        # skin, the rows one under the other
        def list_box():
            return [int(m.opt('PlBox', o)) + d for o, d in (('X', 12), ('Y', 12), ('W', -24), ('H', -24))]

        def field():
            return [int(m.opt('MeasureCreateInput', o)) for o in ('X', 'Y', 'W', 'H')]

        bx, by, bw, bh = list_box()
        fx, fy, fw, fh = field()
        assert by + bh <= fy - 6 and by >= 8 and bh == 6 + 3 * 46 + 24, (list_box(), field())
        assert bx == fx - 16 and bw == fw + 32
        assert int(m.opt('PlRow2', 'Y')) - int(m.opt('PlRow1', 'Y')) == 46 and int(m.opt('PlRow1', 'Y')) == by + 6
        # PlRow's text box stays strictly above PlSub (1 line) while bottom padding covers the whole 46px row
        ini_txt = open(INI_FILE, encoding='utf-8-sig').read()
        for k in range(1, 6):
            sec = re.search(r'(?ms)^\[PlRow%d\]\n(.*?)(?=^\[|\Z)' % k, ini_txt).group(1)
            pad = [int(v) for v in re.search(r'(?m)^Padding=([0-9,]+)', sec).group(1).split(',')]
            assert pad == [16, 7, 16, 21], (k, pad)
        row_h = int(m.opt('PlRow1', 'H'))
        assert row_h == 18 and 7 + row_h + 21 == 46
        assert int(m.opt('PlRow1', 'Y')) + 7 + row_h <= int(m.opt('PlSub1', 'Y'))
        assert m.opt('PlRow1', 'LeftMouseUpAction') is None    # (from the .ini: PlacePick(1))
        # Up / Down in the box (the helper), the mouse over a row: that row is drawn chosen
        empty = 'Rectangle 0,0,1,1 | Fill Color 0,0,0,0 | StrokeWidth 0'
        assert m.opt('PlBox', 'Shape5') == empty
        g.PlaceSel(n, 2)
        assert 'Fill Color 239,241,241,255' in m.opt('PlBox', 'Shape5') and ',' + str(12 + 6 + 46) + ',' in m.opt('PlBox', 'Shape5')
        g.PlaceHover(1)
        assert ',' + str(12 + 6) + ',' in m.opt('PlBox', 'Shape5'), m.opt('PlBox', 'Shape5')
        g.PlaceHover(-1)
        g.PlaceSync()
        assert m.opt('PlBox', 'Shape5') == empty
        g.PlaceList(n - 1)                                 # (an older box: ignored)
        assert m.shown('PlBox')
        # A quick tap on a row: before the plugin closes the box
        open(typed, 'w', encoding='utf-8', newline='').write('WC\nviale rom')
        g.PlacePick(2)
        assert not m.shown('PlBox') and not m.shown('PlRow1') and not os.path.exists(places)
        assert 'Via Manzoni, 20089 Rozzano, Italy' in card_texts(sk), card_texts(sk)
        g.CreateInputClosed(n)                             # the close that follows changes nothing
        assert 'Via Manzoni, 20089 Rozzano, Italy' in card_texts(sk)

        # A slower click: the press closes the box, the list stays for the release
        g.CardField('loc')
        n = box().n
        answer(n, rows)
        g.PlacePress(3)
        open(typed, 'w', encoding='utf-8', newline='').write('WC\nesse')
        g.CreateInputClosed(n)
        assert m.shown('PlBox') and 'esse' in card_texts(sk)
        g.PlaceExpire(n)                                   # (still pressed: it stays)
        assert m.shown('PlBox')
        g.PlacePick(3)
        assert not m.shown('PlBox') and sk.lua.eval('_WC.edit.card.loc') == 'Esselunga, Via Mercato, 1, 20121 Milan, Italy'

        # Esc or a click elsewhere: the list goes, the text typed stays
        g.CardField('loc')
        n = box().n
        answer(n, rows)
        open(typed, 'w', encoding='utf-8', newline='').write('WC\nvia roma')
        g.CreateInputClosed(n)
        assert m.shown('PlBox')
        g.PlaceExpire(n)
        assert not m.shown('PlBox') and 'via roma' in card_texts(sk)
        # a click on another field hides it at once
        g.CardField('loc')
        n = box().n
        answer(n, rows)
        g.CardField('desc')
        assert not m.shown('PlBox') and not os.path.exists(places)
        g.CreateInputClosed(n)
        g.CardBoxes()                                      # (the desc box opens after it)
        g.CreateInputClosed(box().n)
        # Enter (the helper put the chosen place in the box) keeps it; the list goes
        g.CardField('loc')
        n = box().n
        answer(n, rows)
        m.vars['CreateTitle'] = 'Via Manzoni, 20121 Milan, Italy'
        g.CreateSubmit(n)
        assert not m.shown('PlBox') and 'Via Manzoni, 20121 Milan, Italy' in card_texts(sk)
        # the helper found nothing (or Esc): no list
        g.CardField('loc')
        n = box().n
        answer(n, rows)
        answer(n, [])
        assert not m.shown('PlBox')
        g.CreateInputClosed(n)
        # saved with the place chosen
        g.CardTitle()
        m.vars['CreateTitle'] = 'Spesa'
        g.CreateSubmit()
        assert task_params(sk)[-1].endswith('&location=' + enc('Via Manzoni, 20121 Milan, Italy')), task_params(sk)[-1]
        # Under the field where it fits; the list goes with the card
        g.CreateAt(3, zone_y(sk, 3, '10:00'))
        press(sk)
        g.CardField('loc')
        answer(box().n, rows)
        bx, by, bw, bh = list_box()
        fx, fy, fw, fh = field()
        assert by == fy + fh + 6 and by + bh <= 800 - 8, (list_box(), field())
        g.CardClose()
        assert not m.shown('PlBox') and not m.shown('PlRow1')
        sk.check_clean()
    finally:
        sk.close()


def test_place_suggestions_settings():
    # PlaceSuggestions=0: nothing is looked for; PlaceSearchNear says where to look first
    sk = edit_skin(tasks='tasks_v2.ics', PlaceSuggestions=0)
    try:
        m, g = sk.mock, sk.g
        zdir = os.path.join(sk.dir, '@Resources', 'ZOrder')
        os.makedirs(zdir)
        g.CreateAt(2, zone_y(sk, 2, '16:00'))
        press(sk)
        g.CardField('loc')
        assert not os.path.exists(os.path.join(zdir, 'Places.txt'))
        n = sk.lua.eval('_WC.edit.box').n
        open(os.path.join(zdir, 'PlacesOut.txt'), 'w', encoding='utf-8').write('WC %d\nA\tB\tA, B' % n)
        g.PlaceList(n)
        assert not m.shown('PlBox')
        sk.check_clean()
    finally:
        sk.close()
    sk = edit_skin(tasks='tasks_v2.ics', PlaceSearchNear=' 45.46,9.19 ', Language='it')
    try:
        m, g = sk.mock, sk.g
        zdir = os.path.join(sk.dir, '@Resources', 'ZOrder')
        os.makedirs(zdir)
        g.CreateAt(2, zone_y(sk, 2, '16:00'))
        press(sk)
        g.CardField('loc')
        n = sk.lua.eval('_WC.edit.box').n
        assert open(os.path.join(zdir, 'Places.txt'), encoding='utf-8').read().endswith('\n%d\nit\n45.46,9.19' % n)
        open(os.path.join(zdir, 'PlacesOut.txt'), 'w', encoding='utf-8').write('WC %d\nA\tB\tA, B' % n)
        g.PlaceList(n)
        assert m.opt('PlFoot', 'Text') == '© contributori di OpenStreetMap'
        sk.check_clean()
    finally:
        sk.close()


def test_duplicate_events_and_tasks():
    # "Duplicate" in the details: the create form filled in with the item, as in Google Calendar
    sk = edit_skin(tasks='tasks_v2.ics')
    try:
        m, g = sk.mock, sk.g
        add_event(sk, 1, 'BEGIN:VEVENT\nUID:dup1@google.com\nDTSTART:20270302T090000Z\nDTEND:20270302T103000Z\n'
                         'RRULE:FREQ=WEEKLY;BYDAY=TU\nSUMMARY:Corso\nLOCATION:Aula 3\n'
                         'DESCRIPTION:Portare il libro\\ne il quaderno\nEND:VEVENT\n'
                         'BEGIN:VEVENT\nUID:dup2@google.com\nDTSTART:20270301T150000Z\nDTEND:20270301T160000Z\n'
                         'RRULE:FREQ=WEEKLY;COUNT=5\nSUMMARY:Ricco\nDESCRIPTION:<b>grassetto</b>\\n-::~:~::~:~::-\\nJoin: https://meet.google.com/abc\\n-::~:~::~:~::-\nEND:VEVENT\n')
        g.Reload(1)

        def click(text):
            run_action(sk, m.opt(card_el(sk, text), 'LeftMouseUpAction'))

        # A weekly event with a place and a description
        texts = open_card(sk, 'EvBg%d' % event_meter(sk, 'Corso'))
        assert 'Duplicate' in texts, texts
        m.bangs.clear()
        click('Duplicate')
        texts = card_texts(sk)
        start, end = clock_of(utc(2027, 3, 2, 9)), clock_of(utc(2027, 3, 2, 10, 30))
        for t in ('Event', 'Task', 'Tue 2 Mar', start, end, 'Weekly on Tuesday' + ARROW, 'Aula 3',
                  'Portare il libro e il quaderno', 'me@example.com', 'Save'):
            assert t in texts, (t, texts)
        assert m.opt(card_el(sk, 'Event'), 'FontColor') == '4,30,73,255'          # selected
        # the title box opens with the title, the cursor after it
        assert ['!CommandMeasure', 'MeasureCreateInput', 'ExecuteBatch 1'] in m.bangs
        assert m.opt('MeasureCreateInput', 'DefaultValue') == 'Corso'
        assert m.opt('CrDraftTx', 'Text').startswith('Corso')
        press(sk)
        click('Save')
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL + '?action=createevent&cal=&title=Corso'
                                       '&start=' + enc(utc_of_local(2027, 3, 2, int(start[:2]), 0))
                                       + '&end=' + enc(utc_of_local(2027, 3, 2, int(end[:2]), 30))
                                       + '&location=Aula%203&desc=Portare%20il%20libro%0Ae%20il%20quaderno'
                                       '&rrule=FREQ%3DWEEKLY'), task_params(sk)[-1]
        answer(sk, 'OK dupnew@google.com')

        # A rule the form cannot make: not copied (the form shows it); a formatted description is
        # copied as it is, read-only, without its video call block
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Ricco'))
        click('Duplicate')
        texts = card_texts(sk)
        assert 'Does not repeat' + ARROW in texts and 'grassetto' in texts, texts
        assert m.opt(card_el(sk, 'grassetto'), 'LeftMouseUpAction') == NO_DRAG
        assert 'Formatted description' in sk.tip(card_el(sk, 'grassetto'))
        press(sk)
        click('Save')
        assert task_params(sk)[-1].endswith('&title=Ricco&start=' + enc(utc_of_local(2027, 3, 1, int(clock_of(utc(2027, 3, 1, 15))[:2])))
                                            + '&end=' + enc(utc_of_local(2027, 3, 1, int(clock_of(utc(2027, 3, 1, 16))[:2])))
                                            + '&desc=' + enc('<b>grassetto</b>')), task_params(sk)[-1]
        answer(sk, 'OK ricco2@google.com')

        # An all-day event of two days keeps them
        open_card(sk, 'ADBg%d' % sk.all_day()['Gita'])
        click('Duplicate')
        assert 'Thu 4 Mar – Fri 5 Mar' in card_texts(sk), card_texts(sk)
        press(sk)
        click('Save')
        assert task_params(sk)[-1].endswith('?action=createevent&cal=&title=Gita&date=2027-03-04&days=2'), task_params(sk)[-1]
        answer(sk, 'OK gita2@google.com')

        # A task: its list and its details
        open_card(sk, 'ADBg%d' % task_chip(sk))
        click('Duplicate')
        texts = card_texts(sk)
        assert 'Le mie attività' + ARROW in texts and 'capitolo 4 esercizi' in texts and 'Wed 3 Mar' in texts, texts
        assert m.opt(card_el(sk, 'Task'), 'FontColor') == '4,30,73,255'
        assert m.opt('MeasureCreateInput', 'DefaultValue') == 'Simulazione Tema di Esame'
        press(sk)
        click('Save')
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL + '?action=createtask&list=L1'
                                       '&title=Simulazione%20Tema%20di%20Esame&due=2027-03-03'
                                       '&notes=capitolo%204%0Aesercizi'), task_params(sk)[-1]
        answer(sk, 'OK t-dup')
        sk.check_clean()
    finally:
        sk.close()

    # In Italian; without the Tasks script, Duplicate opens Google Calendar's editor filled in
    sk = edit_skin(IcalUrl3='', Language='it')
    try:
        m, g = sk.mock, sk.g
        texts = open_card(sk, 'EvBg%d' % event_meter(sk, 'Mia riunione'))
        assert 'Duplica' in texts, texts
        run_action(sk, m.opt(card_el(sk, 'Duplica'), 'LeftMouseUpAction'))
        assert 'Apri in Google Calendar' in card_texts(sk), card_texts(sk)
        sk.check_clean()
    finally:
        sk.close()


def test_edit_event_fields_all_day_and_series():
    sk = edit_skin(tasks='tasks_v2.ics')
    try:
        m, g = sk.mock, sk.g
        # Only the place changes
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Mia riunione'))
        g.ItemEdit()
        texts = card_texts(sk)
        assert 'Add location' in texts and 'Add description' in texts and 'All day' in texts, texts
        press(sk)
        g.CardField('loc')
        m.vars['CreateTitle'] = 'Sala B'
        g.CreateSubmit()
        g.ItemSave()
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL + '?action=editevent&cal=me%40example.com'
                                       '&uid=mine%40google.com&location=Sala%20B'), task_params(sk)[-1]
        assert 'Sala B' in sk.tip('EvBg%d' % event_meter(sk, 'Mia riunione'))
        answer(sk, 'OK')
        # ...then all day: the place stays shown while the feed catches up
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Mia riunione'))
        g.ItemEdit()
        assert 'Sala B' in card_texts(sk)
        g.CreateToggleAllDay()
        assert not any(re.match(r'\d\d:\d\d$', t) for t in card_texts(sk)), card_texts(sk)
        g.ItemSave()
        assert task_params(sk)[-1].endswith('&uid=mine%40google.com&date=2027-03-05&days=1'), task_params(sk)[-1]
        assert 'Mia riunione' in sk.all_day() and not [t for t in sk.event_titles() if t.startswith('Mia riunione')]
        assert 'Sala B' in sk.tip('ADBg%d' % sk.all_day()['Mia riunione'])
        answer(sk, 'OK')
        # ...and back to a time (9:00 by default)
        open_card(sk, 'ADBg%d' % sk.all_day()['Mia riunione'])
        g.ItemEdit()
        g.CreateToggleAllDay()
        assert '09:00' in card_texts(sk) and '10:00' in card_texts(sk)
        g.ItemSave()
        assert task_params(sk)[-1].endswith('&uid=mine%40google.com&start=' + enc(utc_of_local(2027, 3, 5, 9))
                                            + '&end=' + enc(utc_of_local(2027, 3, 5, 10))), task_params(sk)[-1]
        assert 'Mia riunione' not in sk.all_day()
        answer(sk, 'OK')

        # An event without a title: saved unchanged, nothing is sent (not "(no title)")
        add_event(sk, 1, 'BEGIN:VEVENT\nUID:nt@google.com\nDTSTART:20270305T160000Z\nDTEND:20270305T170000Z\nEND:VEVENT\n')
        g.Reload(1)
        n = len(task_params(sk))
        open_card(sk, 'EvBg%d' % event_meter(sk, '(no title)'))
        g.ItemEdit()
        g.ItemSave()
        assert len(task_params(sk)) == n and not m.shown('CrCard')
        # A rich description (Google Meet block) cannot be edited here
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        g.ItemEdit()
        el = card_el(sk, [t for t in card_texts(sk) if t.startswith('Aula 3.0.3') or t.startswith("'b'")
                          or t.startswith('(b)') or '<b>' in t or 'Aula' in t][0])
        assert m.opt(el, 'LeftMouseUpAction') in (NO_DRAG, None, '') and sk.tip(el).startswith('Formatted description')
        g.CardClose()

        # A recurring event: this event, or all of them (the same day, a new time)
        before = {c: int(m.opt('EvBg%d' % i, 'Y')) for c, i in event_meters(sk, 'Daily').items()}
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[2])
        g.ItemEdit()
        assert 'Only this event will change' not in card_texts(sk) and 'All day' not in card_texts(sk)
        g.CreateAdjust('start', 2)
        g.ItemSave()
        texts = card_texts(sk)
        assert 'Save recurring event:' in texts and 'All events' in texts and 'This event' in texts, texts
        g.ItemSaveAsk(0)
        assert 'Save recurring event:' not in card_texts(sk)
        g.ItemSave()
        g.ItemSave('all')
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL + '?action=editevent&cal=me%40example.com'
                                       '&uid=rec%40google.com&orig=2027-03-03T09%3A00%3A00Z&scope=all'
                                       '&start=2027-03-03T09%3A30%3A00Z&end=2027-03-03T10%3A00%3A00Z'), task_params(sk)[-1]
        after = {c: int(m.opt('EvBg%d' % i, 'Y')) for c, i in event_meters(sk, 'Daily').items()}
        assert sorted(after) == [0, 1, 2, 3, 4] and all(after[c] > before[c] for c in after), (before, after)
        answer(sk, 'OK')
        # the feed has the series at its new time: shown there once, not moved twice
        path = os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics')
        text = open(path, encoding='utf-8', newline='').read()
        set_feed(sk, 1, text.replace('DTSTART:20270301T090000Z\r\nDTEND:20270301T093000Z',
                                     'DTSTART:20270301T093000Z\r\nDTEND:20270301T100000Z'))
        assert {c: int(m.opt('EvBg%d' % i, 'Y')) for c, i in event_meters(sk, 'Daily').items()} == after
        assert not any(k for k in g._WC.edit.changes.keys() if 'rec@google.com' in k)
        # Another day: only that occurrence can change, and the form says so
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[1])
        g.ItemEdit()
        g.CreateAdjust('date', 1)
        assert 'Only this event will change' in card_texts(sk)
        g.ItemSave()
        assert task_params(sk)[-1].endswith('&uid=rec%40google.com&orig=2027-03-02T09%3A30%3A00Z'
                                            '&start=2027-03-03T09%3A30%3A00Z&end=2027-03-03T10%3A00%3A00Z'), task_params(sk)[-1]
        sk.check_clean()
    finally:
        sk.close()


def test_google_script_lists_notes_and_events():
    node = shutil.which('node')
    if not node:
        print('      (skipped: node not installed)')
        return
    import json
    import subprocess
    script = open(os.path.join(ROOT, 'tools', 'GoogleTasksFeed.gs'), encoding='utf-8').read()
    harness = script + r"""
var calls = [];
var Utilities = { formatDate: function () { return '20270301T080000Z'; } };
var PropertiesService = { getScriptProperties: function () { return { getProperty: function () { return null; } }; } };
var ContentService = { MimeType: { ICAL: 'ical' }, createTextOutput: function (s) {
  return { text: s, setMimeType: function () { return this; } }; } };
var Tasks = {
  Tasklists: { list: function () { return { items: [{ id: 'L1', title: 'Le mie attività' }, { id: 'L2', title: 'Sport, palestra' }] }; },
               get: function (id) { return { id: 'L1' }; } },
  Tasks: {
    list: function (id, a) { return { items: id === 'L2' ? [{ id: 's', title: 'Corsa', status: 'needsAction', due: '2027-03-04T00:00:00.000Z' }] : [] }; },
    insert: function (res, list) { calls.push(['tinsert', res, list]); return { id: 'T1' }; },
    patch: function (res, list, task) { calls.push(['tpatch', res, list, task]); },
    move: function (list, task, a) {
      calls.push(['tmove', list, task, a]);
      if (task === 'rep') throw new Error('Recurrent tasks cannot currently be moved between lists');
      return { id: task === 'old' ? 'old' : 'N' + task }; },
    get: function (list, task) {
      calls.push(['tget', list, task]);
      if (task === 'old') throw new Error('Not Found');
      return { id: task }; } } };
var SERIES = { id: 'rec', iCalUID: 'rec@google.com', recurrence: ['RRULE:FREQ=DAILY'],
               start: { dateTime: '2027-03-01T10:00:00+01:00', timeZone: 'Europe/Rome' },
               end: { dateTime: '2027-03-01T10:30:00+01:00', timeZone: 'Europe/Rome' } };
var Calendar = {
  Calendars: { get: function (cal) { calls.push(['calget', cal]); return { timeZone: 'Europe/Rome' }; } },
  Events: {
    insert: function (res, cal) { calls.push(['insert', res, cal]); return { id: 'new1', iCalUID: 'new1@google.com' }; },
    list: function (cal, a) {
      if (a.iCalUID === 'rec@google.com') return { items: [SERIES] };
      if (a.iCalUID === 'one@google.com') return { items: [{ id: 'one', start: { dateTime: '2027-03-03T10:00:00Z' },
                                                             end: { dateTime: '2027-03-03T11:00:00Z' } }] };
      if (a.iCalUID === 'day@google.com') return { items: [{ id: 'day', start: { date: '2027-03-03' } }] };
      return { items: [] }; },
    patch: function (res, cal, id) { calls.push(['patch', res, cal, id]); },
    move: function (cal, id, to) { calls.push(['move', cal, id, to]); } } };
function w(p) { var n = calls.length; var r = doGet({ parameter: p }).text; return [r, calls.slice(n)]; }
var C = 'me@example.com';
var long = new Array(4002).join('x');
process.stdout.write(JSON.stringify({
  feed: buildFeed(),
  task: w({ action: 'createtask', list: 'L2', title: 'Esame', due: '2027-03-05', notes: 'riga 1\nriga 2' }),
  taskLong: w({ action: 'createtask', title: 'Esame', due: '2027-03-05', notes: long }),
  notes: w({ action: 'edittask', list: 'L1', task: 't1', notes: '' }),
  move: w({ action: 'movetask', list: 'L1', task: 't1', tolist: 'L2' }),
  moveSame: w({ action: 'movetask', list: 'L1', task: 't1', tolist: 'L1' }),
  moveRep: w({ action: 'movetask', list: 'L1', task: 'rep', tolist: 'L2' }),
  moveIgnored: w({ action: 'movetask', list: 'L1', task: 'old', tolist: 'L2' }),
  moveNoList: w({ action: 'movetask', list: 'L1', task: 't1' }),
  ev: w({ action: 'createevent', cal: '', title: 'Corso', start: '2027-03-03T09:00:00Z', end: '2027-03-03T10:00:00Z',
          location: 'Aula 3', desc: 'Libro', rrule: 'FREQ=WEEKLY;BYDAY=MO,WE' }),
  evDay: w({ action: 'createevent', cal: C, title: 'Ferie', date: '2027-03-03', days: '1', rrule: 'FREQ=YEARLY' }),
  evBadRule: w({ action: 'createevent', title: 'X', start: '2027-03-03T09:00:00Z', end: '2027-03-03T10:00:00Z', rrule: 'FREQ=HOURLY' }),
  place: w({ action: 'editevent', cal: C, uid: 'one@google.com', location: '', desc: 'Nuova' }),
  toAllDay: w({ action: 'editevent', cal: C, uid: 'one@google.com', date: '2027-03-04', days: '1' }),
  toTimed: w({ action: 'editevent', cal: C, uid: 'day@google.com', start: '2027-03-03T09:00:00Z', end: '2027-03-03T10:00:00Z' }),
  all: w({ action: 'editevent', cal: C, uid: 'rec@google.com', orig: '2027-03-03T09:00:00Z', scope: 'all', title: 'Daily 2',
           start: '2027-03-03T09:30:00Z', end: '2027-03-03T10:15:00Z' }),
  allTexts: w({ action: 'editevent', cal: C, uid: 'rec@google.com', orig: '2027-03-03T09:00:00Z', scope: 'all', location: 'Sala' }),
  allOtherDay: w({ action: 'editevent', cal: C, uid: 'rec@google.com', orig: '2027-03-03T09:00:00Z', scope: 'all',
                  start: '2027-03-04T09:30:00Z', end: '2027-03-04T10:00:00Z' }),
  allAllDay: w({ action: 'editevent', cal: C, uid: 'rec@google.com', orig: '2027-03-03T09:00:00Z', scope: 'all', date: '2027-03-03', days: '1' }),
  repOne: w({ action: 'editevent', cal: C, uid: 'one@google.com', rrule: 'FREQ=YEARLY;BYMONTH=3;BYMONTHDAY=3' }),
  repAll: w({ action: 'editevent', cal: C, uid: 'rec@google.com', orig: '2027-03-03T09:00:00Z', scope: 'all',
              rrule: 'FREQ=MONTHLY;BYMONTHDAY=3' }),
  noRepeat: w({ action: 'editevent', cal: C, uid: 'rec@google.com', orig: '2027-03-03T09:00:00Z', scope: 'all', rrule: '',
                start: '2027-03-03T09:00:00Z', end: '2027-03-03T09:30:00Z' }),
  repOcc: w({ action: 'editevent', cal: C, uid: 'rec@google.com', orig: '2027-03-03T09:00:00Z', rrule: 'FREQ=DAILY' }),
  calOcc: w({ action: 'editevent', cal: C, uid: 'rec@google.com', orig: '2027-03-03T09:00:00Z', tocal: 'fam' }),
  repBad: w({ action: 'editevent', cal: C, uid: 'one@google.com', rrule: 'FREQ=WEEKLY;BYSETPOS=1' }),
  toCal: w({ action: 'editevent', cal: C, uid: 'one@google.com', tocal: 'fam' }),
  toCalAll: w({ action: 'editevent', cal: C, uid: 'rec@google.com', orig: '2027-03-03T09:00:00Z', scope: 'all', title: 'X', tocal: 'fam' }),
  toCalSame: w({ action: 'editevent', cal: C, uid: 'one@google.com', tocal: C })
}));
"""
    res = subprocess.run([node, '-'], input=harness, capture_output=True, encoding='utf-8')
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    C = 'me@example.com'
    feed = out['feed']
    assert ('X-WR-CALNAME:Google Tasks\r\nX-WC-VERSION:6\r\nX-WC-LIST;ID=L1;DEFAULT=1:Le mie attività\r\n'
            'X-WC-LIST;ID=L2:Sport\\, palestra\r\nBEGIN:VEVENT') in feed, feed
    lua = new_runtime(MockSkin({}, ini_sections()))
    wc = lua.globals()._WC
    wc.cfg.lang, wc.cfg.showDeclined, wc.cfg.scriptFeed = wc.LANGS.en, True, 3
    wc.parseICS(feed, 3)
    lists = wc.edit.taskLists
    assert wc.edit.scriptV == 6 and [(lists[i].id, lists[i].title, lists[i].default) for i in (1, 2)] == \
        [('L1', 'Le mie attività', True), ('L2', 'Sport, palestra', False)]
    assert out['task'] == ['OK T1', [['tinsert', {'title': 'Esame', 'notes': 'riga 1\nriga 2', 'due': '2027-03-05T00:00:00.000Z'}, 'L2']]]
    assert out['taskLong'] == ['ERROR notes too long', []]
    assert out['notes'] == ['OK', [['tpatch', {'notes': ''}, 'L1', 't1']]]
    assert out['move'] == ['OK Nt1', [['tmove', 'L1', 't1', {'destinationTasklist': 'L2'}], ['tget', 'L2', 'Nt1']]], out['move']
    assert out['moveSame'] == ['OK t1', []]
    assert out['moveRep'][0] == 'ERROR Recurrent tasks cannot currently be moved between lists'
    assert out['moveIgnored'][0] == 'ERROR the task stayed in its list: Not Found' and out['moveNoList'] == ['ERROR missing list or task', []]
    assert out['ev'] == ['OK new1@google.com', [['calget', 'primary'], ['insert', {
        'summary': 'Corso', 'start': {'dateTime': '2027-03-03T09:00:00Z', 'timeZone': 'Europe/Rome'},
        'end': {'dateTime': '2027-03-03T10:00:00Z', 'timeZone': 'Europe/Rome'}, 'location': 'Aula 3', 'description': 'Libro',
        'recurrence': ['RRULE:FREQ=WEEKLY;BYDAY=MO,WE']}, 'primary']]], out['ev']
    assert out['evDay'][1] == [['insert', {'summary': 'Ferie', 'start': {'date': '2027-03-03'}, 'end': {'date': '2027-03-04'},
                                           'recurrence': ['RRULE:FREQ=YEARLY']}, C]], out['evDay']
    assert out['evBadRule'] == ['ERROR bad repeat', []]
    assert out['place'] == ['OK', [['patch', {'location': '', 'description': 'Nuova'}, C, 'one']]], out['place']
    assert out['toAllDay'][1] == [['patch', {'start': {'date': '2027-03-04', 'dateTime': None, 'timeZone': None},
                                             'end': {'date': '2027-03-05', 'dateTime': None, 'timeZone': None}}, C, 'one']], out['toAllDay']
    assert out['toTimed'][1] == [['patch', {'start': {'dateTime': '2027-03-03T09:00:00Z', 'date': None},
                                            'end': {'dateTime': '2027-03-03T10:00:00Z', 'date': None}}, C, 'day']], out['toTimed']
    # the series moves by 30 minutes and lasts 45, in its own time zone
    assert out['all'] == ['OK', [['patch', {'summary': 'Daily 2',
                                            'start': {'dateTime': '2027-03-01T09:30:00.000Z', 'timeZone': 'Europe/Rome'},
                                            'end': {'dateTime': '2027-03-01T10:15:00.000Z', 'timeZone': 'Europe/Rome'}}, C, 'rec']]], out['all']
    assert out['allTexts'] == ['OK', [['patch', {'location': 'Sala'}, C, 'rec']]]
    assert out['allOtherDay'] == ['ERROR bad time', []] and out['allAllDay'][0] == 'ERROR change it in Google Calendar'
    # a new repeat: the event repeats in the calendar's time zone; a series keeps its own
    assert out['repOne'] == ['OK', [['calget', C], ['patch', {
        'recurrence': ['RRULE:FREQ=YEARLY;BYMONTH=3;BYMONTHDAY=3'],
        'start': {'dateTime': '2027-03-03T10:00:00Z', 'timeZone': 'Europe/Rome'},
        'end': {'dateTime': '2027-03-03T11:00:00Z', 'timeZone': 'Europe/Rome'}}, C, 'one']]], out['repOne']
    assert out['repAll'] == ['OK', [['patch', {'recurrence': ['RRULE:FREQ=MONTHLY;BYMONTHDAY=3']}, C, 'rec']]], out['repAll']
    # no longer repeating: the series keeps the occurrence, at its times
    assert out['noRepeat'] == ['OK', [['patch', {'start': {'dateTime': '2027-03-03T09:00:00Z'},
                                                 'end': {'dateTime': '2027-03-03T09:30:00Z'}, 'recurrence': []}, C, 'rec']]], out['noRepeat']
    assert out['repOcc'] == ['ERROR change it in Google Calendar', []] and out['calOcc'] == ['ERROR change it in Google Calendar', []]
    assert out['repBad'] == ['ERROR bad repeat', []]
    # another calendar: moved, after the other changes
    assert out['toCal'] == ['OK', [['move', C, 'one', 'fam']]], out['toCal']
    assert out['toCalAll'] == ['OK', [['patch', {'summary': 'X'}, C, 'rec'], ['move', C, 'rec', 'fam']]], out['toCalAll']
    assert out['toCalSame'] == ['OK', []], out['toCalSame']


def test_typed_text_is_cleaned():
    sk = create_skin()
    try:
        clean = sk.lua.eval('function(s, one) return _WC.edit.cleanText(s, one) end')
        family = '\U0001F468\u200d\U0001F469\u200d\U0001F467'
        for text, one, want in [
                ('  Riunione  ', True, 'Riunione'),
                ('\u00a0\u200b\u3000\ufeff', True, ''),                 # spaces of other scripts, zero-width
                ('\u2800\u3164\u200e\u202e\t\r\n', True, ''),           # fillers, direction marks
                ('a\tb  c\r\nd', True, 'a b c d'),                     # one line, single spaces
                ('a\x00b\x07c\x7fd\u0085e', True, 'abcde'),            # control characters
                ('riga 1\r\nriga 2\n  ', False, 'riga 1\nriga 2'),     # notes keep their lines
                ('\u00a0Caff\u00e8 \u00e0 \u00a0', True, 'Caff\u00e8 \u00e0'),
                (family + ' ', True, family),                           # (a zero-width joiner inside stays)
                ('.', True, '.')]:
            assert clean(text, one) == want, (text, clean(text, one), want)
    finally:
        sk.close()


def test_a_title_that_shows_nothing_is_not_saved():
    # A title of blanks or invisible characters is no title: the forms say so and send nothing
    sk = edit_skin(tasks='tasks_v2.ics')
    try:
        m, g = sk.mock, sk.g
        typed = os.path.join(sk.dir, '@Resources', 'ZOrder', 'Typed.txt')
        os.makedirs(os.path.dirname(typed))
        n = len(task_params(sk))
        # Enter on it: the box closes, the reason under the title
        g.CreateAt(2, zone_y(sk, 2, '16:00'))
        m.vars['CreateTitle'] = '\u00a0\u200b '
        g.CreateSubmit()
        assert len(task_params(sk)) == n and m.shown('CrCard')
        assert 'Add title' in card_texts(sk) and 'Not saved: add a title' in card_texts(sk), card_texts(sk)
        # Save: the box opens again to type it, the reason stays
        m.bangs.clear()
        run_action(sk, m.opt(card_el(sk, 'Save'), 'LeftMouseUpAction'))
        assert ['!CommandMeasure', 'MeasureCreateInput', 'ExecuteBatch 1'] in m.bangs and len(task_params(sk)) == n
        assert 'Not saved: add a title' in card_texts(sk)
        # A title typed: the reason goes; saved on one line, without control characters
        open(typed, 'w', encoding='utf-8', newline='').write('WC\n\u3000')
        g.CreateInputClosed()
        assert 'Not saved: add a title' in card_texts(sk)
        g.CardTitle()
        open(typed, 'w', encoding='utf-8', newline='').write('WC\nEsame')
        g.CreateInputClosed()
        assert 'Esame' in card_texts(sk) and not any(t.startswith('Not saved') for t in card_texts(sk)), card_texts(sk)
        g.CardField('loc')
        m.vars['CreateTitle'] = 'Via Roma 1\r\nMilano '
        g.CreateSubmit()
        g.CardTitle()
        m.vars['CreateTitle'] = ' Esame\tdi  fisica\r\n(orale)\x07 '
        g.CreateSubmit()
        assert task_params(sk)[-1].split('&title=')[1].startswith(enc('Esame di fisica (orale)') + '&start='), task_params(sk)[-1]
        assert '&location=' + enc('Via Roma 1 Milano') in task_params(sk)[-1], task_params(sk)[-1]
        answer(sk, 'OK n1@google.com')
        # A task too; its details keep their lines
        g.CreateAllDay(4)
        m.vars['CreateTitle'] = '\u3000'
        g.CreateSubmit()
        assert len(task_params(sk)) == n + 1 and 'Not saved: add a title' in card_texts(sk)
        g.CardField('notes')
        m.vars['CreateTitle'] = 'riga 1\r\nriga 2  '
        g.CreateSubmit()
        g.CardTitle()
        m.vars['CreateTitle'] = 'Compito'
        g.CreateSubmit()
        assert task_params(sk)[-1].endswith('&title=Compito&due=2027-03-05&notes=' + enc('riga 1\nriga 2')), task_params(sk)[-1]
        answer(sk, 'OK t9')
        # A typed """ breaks the quotes of Command1: the helper's copy has the title
        g.CreateAt(3, zone_y(sk, 3, '16:00'))
        open(typed, 'w', encoding='utf-8', newline='').write('WC\nSerata """jazz"""')
        m.vars['CreateTitle'] = 'Serata '
        g.CreateSubmit()
        assert '&title=' + enc('Serata """jazz"""') + '&' in task_params(sk)[-1], task_params(sk)[-1]
        answer(sk, 'OK n2@google.com')
        # The edit form: an invisible title keeps the old one, nothing to send
        k = len(task_params(sk))
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Mia riunione'))
        g.ItemEdit()
        m.vars['CreateTitle'] = '\u00a0\u200b'
        g.CreateSubmit()
        assert len(task_params(sk)) == k and not m.shown('CrCard')
        assert event_meter(sk, 'Mia riunione')
        sk.check_clean()
    finally:
        sk.close()
    # Italian
    sk = edit_skin(Language='it')
    try:
        sk.g.CreateAt(2, zone_y(sk, 2, '16:00'))
        sk.mock.vars['CreateTitle'] = ' '
        sk.g.CreateSubmit()
        assert 'Non salvato: aggiungi un titolo' in card_texts(sk), card_texts(sk)
    finally:
        sk.close()


def test_google_tasks_script_refuses_blank_titles():
    node = shutil.which('node')
    if not node:
        print('      (skipped: node not installed)')
        return
    import json
    import subprocess
    script = open(os.path.join(ROOT, 'tools', 'GoogleTasksFeed.gs'), encoding='utf-8').read()
    harness = script + r"""
var inserted = [];
var PropertiesService = { getScriptProperties: function () { return { getProperty: function () { return null; } }; } };
var ContentService = { MimeType: { ICAL: 'ical' }, createTextOutput: function (s) {
  return { text: s, setMimeType: function () { return this; } }; } };
var Tasks = { Tasks: { insert: function (res) { inserted.push(res.title); return { id: 't1' }; } } };
var Calendar = { Events: { insert: function (res) { inserted.push(res.summary); return { iCalUID: 'e1' }; } } };
function run(p) { return doGet({ parameter: p }).text; }
var T = '2027-03-05T10:00:00Z';
process.stdout.write(JSON.stringify({
  blankTask: run({ action: 'createtask', title: ' \u00a0\u200b', due: '2027-03-05' }),
  blankEvent: run({ action: 'createevent', title: '\u3000\u2800', start: T, end: '2027-03-05T11:00:00Z' }),
  task: run({ action: 'createtask', title: 'Compito', due: '2027-03-05' }),
  noLength: run({ action: 'createevent', title: 'Promemoria', start: T, end: T }),
  backwards: run({ action: 'createevent', title: 'X', start: T, end: '2027-03-05T09:00:00Z' }),
  inserted: inserted }));
"""
    res = subprocess.run([node, '-'], input=harness, capture_output=True, encoding='utf-8')
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert out['blankTask'] == 'ERROR bad title' and out['blankEvent'] == 'ERROR bad title', out
    assert out['task'] == 'OK t1' and out['noLength'] == 'OK e1', out
    assert out['backwards'] == 'ERROR end before start', out
    assert out['inserted'] == ['Compito', 'Promemoria'], out


def test_resizing_with_the_grip():
    sk = Skin(WORKAREAX='0', WORKAREAY='0', WORKAREAWIDTH='1536', WORKAREAHEIGHT='816',
              CURRENTCONFIGX='100', CURRENTCONFIGY='0', CURRENTCONFIG='WeeklyCalendar')
    try:
        os.makedirs(os.path.join(sk.dir, '@Resources', 'ZOrder'))
        resize_txt = os.path.join(sk.dir, '@Resources', 'ZOrder', 'Resize.txt')
        sk.start(2027, 3, 3, 12)
        m, g = sk.mock, sk.g
        W, H = int(m.vars['Width']), int(m.vars['Height'])
        assert (m.opt('SzGrip', 'X'), m.opt('SzGrip', 'Y')) == (str(W - 16), str(H - 16))
        assert not m.shown('SzGrip')
        g.SizeHover(1)
        assert m.shown('SzGrip')
        g.SizeHover(0)
        assert not m.shown('SzGrip')

        # Pressed 8 px inside the grip: the layer reaches the edges of the work area
        g.ResizeStart(8, 8)
        assert m.shown('SzArea') and m.shown('SzPrev')
        assert (m.opt('SzArea', 'W'), m.opt('SzArea', 'H')) == ('1436', '816')
        assert open(resize_txt, encoding='utf-8').read() == 'WeeklyCalendar'
        g.ResizeMove(1000, 600, 1436, 816)
        assert m.opt('SzTx', 'Text') == '1008 × 608', m.opt('SzTx', 'Text')
        g.ResizeMove(800, 480, 1149, 653)  # the helper's pixels at 125%
        assert m.opt('SzTx', 'Text') == '1008 × 608', m.opt('SzTx', 'Text')
        assert 'Rectangle 1,1,1006,606,' in m.opt('SzPrev', 'Shape')
        g.ResizeEnd(1000, 600)
        assert not os.path.exists(resize_txt)
        assert not m.shown('SzArea') and not m.shown('SzPrev') and not m.shown('SzTx')
        assert m.opt('BG', 'Shape').startswith('Rectangle 0,0,1008,608,'), m.opt('BG', 'Shape')
        assert (m.opt('SzGrip', 'X'), m.opt('SzGrip', 'Y')) == ('992', '592')
        private = os.path.join(sk.dir, '@Resources') + os.sep + 'Private.inc'
        assert ['!WriteKeyValue', 'Variables', 'Width', 1008, private] in m.bangs
        assert ['!WriteKeyValue', 'Variables', 'Height', 608, private] in m.bangs
        assert ['!SetVariable', 'Width', 1008] in m.bangs

        # Never smaller than 800 x 440 nor past the work area
        g.ResizeStart(16, 16)
        g.ResizeEnd(50, 30)
        assert m.opt('BG', 'Shape').startswith('Rectangle 0,0,800,440,')
        g.ResizeStart(16, 16)
        g.ResizeMove(3000, 3000, 1436, 816)
        assert m.opt('SzTx', 'Text') == '1436 × 816'
        # A right click cancels; the layer stays to take the left button's release (on an
        # empty hour it would open the card to create an event), which then does nothing
        g.ResizeCancel(1)
        assert not m.shown('SzPrev') and not m.shown('SzTx') and not os.path.exists(resize_txt)
        assert m.shown('SzArea')
        g.ResizeMove(900, 600, 1436, 816)
        assert not m.shown('SzPrev')
        g.ResizeEnd(900, 600)
        assert not m.shown('SzArea')
        assert m.opt('BG', 'Shape').startswith('Rectangle 0,0,800,440,')
        g.ResizeEnd(900, 600)  # (a release after the end does nothing)
        assert m.opt('BG', 'Shape').startswith('Rectangle 0,0,800,440,')
        # Leaving the skin (onto the taskbar: the release comes outside) ends it at the size
        # shown, out to the edge when near it; after a right click it only ends
        g.ResizeStart(16, 16)
        g.ResizeMove(950, 795, 1436, 816)
        g.SizeHover(0)
        assert not m.shown('SzArea') and not m.shown('SzPrev') and not os.path.exists(resize_txt)
        assert m.opt('BG', 'Shape').startswith('Rectangle 0,0,950,816,'), m.opt('BG', 'Shape')
        g.ResizeEnd(900, 600)
        assert m.opt('BG', 'Shape').startswith('Rectangle 0,0,950,816,')
        g.ResizeStart(16, 16)
        g.ResizeMove(1200, 700, 1436, 816)
        g.ResizeCancel(1)
        g.SizeHover(0)
        assert not m.shown('SzArea')
        assert m.opt('BG', 'Shape').startswith('Rectangle 0,0,950,816,')
        g.SizeHover(1)
        assert m.shown('SzGrip')

        # Not while a card is open; the month view has the grip too
        g.CreateNew()
        g.ResizeStart(8, 8)
        assert not m.shown('SzArea')
        g.CardClose()
        g.SetView('month')
        assert (m.opt('SzGrip', 'X'), m.opt('SzGrip', 'Y')) == ('934', '800')
        sk.check_clean()
    finally:
        sk.close()


def test_narrow_toolbar_keeps_the_sync_text_clear():
    def sync_left(m):
        text = m.opt('TbSync', 'Text')
        return int(m.opt('TbSync', 'X')) - (len(text) * 8 * 4 / 3 * 0.52 + 8)

    # (the gear and minimize buttons take 40 px each)
    for width, week, text, btn in ((1400, True, 'Updated at 12:00', 1), (884, False, 'Updated at 12:00', 0),
                                   (844, False, '', 0), (924, False, 'Updated at 12:00', 1),
                                   (884, False, '', 1), (844, False, '', 1)):
        sk = Skin(Width=width, ShowMinimizeButton=btn)
        try:
            sk.start(2027, 3, 3, 12)
            sk.g.Reload(1)
            m = sk.mock
            assert m.shown('BtnMini') == bool(btn) and m.shown('BtnSettings'), width
            assert int(m.opt('ViewSegBg', 'X')) + 8 <= int(m.opt('BtnSettings', 'X')), width
            if btn:
                assert int(m.opt('BtnSettings', 'X')) + 32 <= int(m.opt('BtnMini', 'X')), width
            assert m.shown('TbWeek') == week, width
            assert m.opt('TbSync', 'Text') == text, (width, m.opt('TbSync', 'Text'))
            right = (int(m.opt('TbWeekBg', 'X')) + int(m.opt('TbWeekBg', 'W'))) if week else \
                int(m.opt('TbTitle', 'X')) + len(m.opt('TbTitle', 'Text')) * 16 * 4 / 3 * 0.52
            assert sync_left(m) >= right + 16, (width, sync_left(m), right)
            sk.check_clean()
        finally:
            sk.close()


def overdue_ics(*tasks):
    """A tasks feed: (id, YYYYMMDD[, status[, False: an older script, no ids]])."""
    out = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'X-WR-CALNAME:Google Tasks', 'X-WC-VERSION:3']
    for task in tasks:
        tid, day = task[0], task[1]
        status = task[2] if len(task) > 2 else 'NEEDS-ACTION'
        out += ['BEGIN:VEVENT', 'UID:%s@tasks.google.com' % tid, 'DTSTAMP:20270301T080000Z',
                'DTSTART;VALUE=DATE:%s' % day, 'SUMMARY:Task %s' % tid, 'X-WC-TASK:%s' % status]
        if len(task) < 4:
            out += ['X-WC-TASKLIST:L1', 'X-WC-TASKID:%s' % tid]
        out += ['END:VEVENT']
    return '\r\n'.join(out + ['END:VCALENDAR', ''])


def overdue_skin(*tasks, **kw):
    """A skin on Wednesday 3 March 2027 (at 08:00) with that tasks feed."""
    kw.setdefault('IcalUrl3', SCRIPT_URL)
    sk = Skin(**kw)
    with open(os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics'), 'w', encoding='utf-8', newline='') as f:
        f.write(overdue_ics(*tasks))
    sk.start(2027, 3, 3, 8)
    return sk


def overdue_days(sk):
    """Title of each task shown -> its day of March 2027."""
    wc = sk.g._WC
    first = wc.daysFromCivil(2027, 3, 1)
    items = wc.buildInstances(first, first + 40)
    return {it.title: it.sDay - first + 1 for it in items.values() if it.task}


def test_overdue_tasks_go_to_today_with_undo():
    sk = overdue_skin(('a', '20270301'), ('b', '20270302'),
                      ('done', '20270302', 'COMPLETED'),   # done: stays
                      ('old', '20270302', 'NEEDS-ACTION', False),  # no ids: the skin cannot move it
                      ('now', '20270303'), ('next', '20270305'), Language='it')
    try:
        m, g = sk.mock, sk.g
        assert overdue_days(sk) == {'Task a': 1, 'Task b': 2, 'Task done': 2, 'Task old': 2,
                                    'Task now': 3, 'Task next': 5}
        # Only the open tasks of past days count
        assert m.shown('BtnOverdue') and m.shown('BtnOverdueTxt')
        assert m.opt('BtnOverdueTxt', 'Text') == 'Porta a oggi (2)'
        assert sk.tip('BtnOverdue') == 'Clic: sposta a oggi le 2 attività non completate dei giorni passati'
        assert m.opt('Rainmeter', 'ContextTitle16') == 'Porta a oggi 2 attività'
        # At once on screen, nothing sent yet: the button leaves and the bar offers Undo
        ini = open(INI_FILE, encoding='utf-8').read()
        for meter in ('BtnOverdue', 'BtnOverdueTxt'):
            assert 'OverdueMove()' in ini.split('[%s]' % meter)[1].split('\n\n')[0]
        g.OverdueMove()
        assert overdue_days(sk) == {'Task a': 3, 'Task b': 3, 'Task done': 2, 'Task old': 2,
                                    'Task now': 3, 'Task next': 5}
        assert not m.shown('BtnOverdue') and not m.shown('BtnOverdueTxt')
        assert m.opt('Rainmeter', 'ContextTitle16') == 'Nessuna attività in ritardo'
        assert m.shown('ToastBg') and m.opt('ToastTx', 'Text') == '2 attività spostate a oggi'
        assert ['!EnableMeasure', 'MeasureTick'] in m.bangs and not task_params(sk)
        g.OverdueMove()  # nothing else to move
        assert not task_params(sk)
        # Undo: back on their days, nothing sent
        m.bangs.clear()
        g.ItemUndo()
        assert overdue_days(sk)['Task a'] == 1 and overdue_days(sk)['Task b'] == 2
        assert m.shown('BtnOverdue') and not m.shown('ToastBg') and not task_params(sk)
        assert m.opt('Rainmeter', 'ContextTitle16') == 'Porta a oggi 2 attività'
        # Again, from the context menu's action: the requests go out one at a time, 8 s later
        assert 'OverdueMove()' in open(INI_FILE, encoding='utf-8').read().split('ContextAction16=')[1].split('\n')[0]
        g.OverdueMove()
        sk.at(2027, 3, 3, 8, 0, 5)
        g.Tick()
        assert not task_params(sk) and m.shown('ToastBg')
        sk.at(2027, 3, 3, 8, 0, 9)
        g.Tick()
        assert not m.shown('ToastBg')
        base = '-s -f -L -m 30 ' + SCRIPT_URL + '?action=move&list=L1&task=%s&due=2027-03-03'
        assert task_params(sk) == [base % 'a'], task_params(sk)
        # One download of the feed, after the last answer
        m.bangs.clear()
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        assert task_params(sk) == [base % 'b'] and ['!CommandMeasure', 'MeasureICS3', 'Update'] not in m.bangs
        m.bangs.clear()
        g.TaskResult()
        assert not task_params(sk) and ['!CommandMeasure', 'MeasureICS3', 'Update'] in m.bangs
        # The feed has the new dates: they stay, and the button stays away
        with open(os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics'), 'w', encoding='utf-8', newline='') as f:
            f.write(overdue_ics(('a', '20270303'), ('b', '20270303'), ('done', '20270302', 'COMPLETED'),
                                ('old', '20270302', 'NEEDS-ACTION', False), ('now', '20270303'), ('next', '20270305')))
        g.Reload(3)
        assert overdue_days(sk)['Task a'] == 3 and not m.shown('BtnOverdue')
        sk.check_clean()
    finally:
        sk.close()


def test_overdue_task_google_refuses_or_moved_meanwhile():
    # Google refuses one: it goes back, the toolbar says so, the other one stays moved
    sk = overdue_skin(('a', '20270301'), ('b', '20270302'))
    try:
        m, g = sk.mock, sk.g
        assert m.opt('BtnOverdueTxt', 'Text') == 'Move to today (2)'
        assert sk.tip('BtnOverdueTxt') == 'Click: move the 2 unfinished tasks of past days to today'
        assert m.opt('Rainmeter', 'ContextTitle16') == 'Move 2 tasks to today'
        g.OverdueMove()
        assert m.opt('ToastTx', 'Text') == '2 tasks moved to today'
        sk.at(2027, 3, 3, 8, 0, 9)
        g.Tick()
        m.measure_values['MeasureTaskAction'] = 'ERROR Forbidden'
        g.TaskResult()
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        assert overdue_days(sk) == {'Task a': 1, 'Task b': 3}
        assert m.shown('BtnOverdue') and m.opt('BtnOverdueTxt', 'Text') == 'Move to today (1)'
        assert sk.tip('BtnOverdue') == 'Click: move the unfinished task of a past day to today'
        assert m.opt('Rainmeter', 'ContextTitle16') == 'Move 1 task to today'
        # (the success that followed does not hide it; a new move starts clean)
        assert g._WC.LANGS.en.taskError in m.opt('TbSync', 'Text') and 'Forbidden' in sk.tip('TbSync')
        g.OverdueMove()
        assert m.opt('ToastTx', 'Text') == '1 task moved to today'
        sk.at(2027, 3, 3, 8, 0, 20)
        g.Tick()
        g.TaskResult()
        assert g._WC.LANGS.en.taskError not in m.opt('TbSync', 'Text') and not m.shown('BtnOverdue')
        sk.check_clean()
    finally:
        sk.close()
    # Put on another day during the Undo time: that change wins over the move...
    sk = overdue_skin(('a', '20270301'), ('b', '20270302'))
    try:
        m, g = sk.mock, sk.g
        g.OverdueMove()
        i = task_chip(sk, '○ Task a')
        g.DragStart(i)
        g.DragOver(2)
        g.DragOver(4)
        g.DragDrop(4)
        assert overdue_days(sk) == {'Task a': 5, 'Task b': 3}
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        sk.at(2027, 3, 3, 8, 0, 9)
        g.Tick()
        base = '-s -f -L -m 30 ' + SCRIPT_URL + '?action=move&list=L1&task=%s&due=%s'
        assert task_params(sk) == [base % ('a', '2027-03-05'), base % ('b', '2027-03-03')], task_params(sk)
        sk.check_clean()
    finally:
        sk.close()
    # ... and over Undo
    sk = overdue_skin(('a', '20270301'), ('b', '20270302'))
    try:
        m, g = sk.mock, sk.g
        g.OverdueMove()
        i = task_chip(sk, '○ Task a')
        g.DragStart(i)
        g.DragOver(2)
        g.DragOver(4)
        g.DragDrop(4)
        g.ItemUndo()
        assert overdue_days(sk) == {'Task a': 5, 'Task b': 2}
        assert m.opt('BtnOverdueTxt', 'Text') == 'Move to today (1)'
        sk.check_clean()
    finally:
        sk.close()


def test_overdue_button_a_new_deletion_sends_the_move_first():
    sk = overdue_skin(('a', '20270301'), ('now', '20270303'))
    try:
        m, g = sk.mock, sk.g
        g.OverdueMove()
        assert not task_params(sk)
        open_card(sk, 'ADBg%d' % sk.all_day()['○ Task now'])
        g.ItemDelete('one')
        assert task_params(sk)[0].endswith('?action=move&list=L1&task=a&due=2027-03-03'), task_params(sk)
        assert m.opt('ToastTx', 'Text') == 'Task deleted'
        sk.check_clean()
    finally:
        sk.close()


def test_overdue_button_narrow_toolbar_and_setting():
    tasks = (('a', '20270301'), ('b', '20270302'))

    def bounds(m):
        x, w = int(m.opt('BtnOverdue', 'X')), int(m.opt('BtnOverdue', 'W'))
        return x, x + w

    # Wide: the sync text is left of the button, the button left of the switcher
    sk = overdue_skin(*tasks, Width=1400)
    try:
        sk.g.Reload(1)
        m = sk.mock
        x0, x1 = bounds(m)
        assert x1 + 12 == int(m.opt('ViewSegBg', 'X')) and m.shown('TbWeek')
        assert int(m.opt('TbSync', 'X')) == x0 - 16 and m.opt('TbSync', 'Text') == 'Updated at 08:00'
        sk.check_clean()
    finally:
        sk.close()
    # Narrower: the week badge leaves, then the time; then the number alone, then the button
    shown, last = [], None
    for width in range(1400, 799, -20):
        sk = overdue_skin(*tasks, Width=width)
        try:
            sk.g.Reload(1)
            m = sk.mock
            pill = m.shown('BtnOverdue') and m.opt('BtnOverdueTxt', 'Text')
            state = (m.shown('TbWeek'), m.opt('TbSync', 'Text'), pill)
            if state != last:
                shown.append(state)
                last = state
            # nothing overlaps
            if pill:
                x0, x1 = bounds(m)
                assert x1 <= int(m.opt('ViewSegBg', 'X')), width
                right = (int(m.opt('TbWeekBg', 'X')) + int(m.opt('TbWeekBg', 'W'))) if m.shown('TbWeek') else \
                    int(m.opt('TbTitle', 'X')) + len(m.opt('TbTitle', 'Text')) * 16 * 4 / 3 * 0.52
                left = x0
                if m.opt('TbSync', 'Text'):
                    left = int(m.opt('TbSync', 'X')) - (len(m.opt('TbSync', 'Text')) * 8 * 4 / 3 * 0.52 + 8)
                assert left >= right, (width, left, right)
            sk.check_clean()
        finally:
            sk.close()
    assert shown[0] == (True, 'Updated at 08:00', 'Move to today (2)'), shown
    assert shown[-1][2] in ('\u2192 2', False), shown
    assert any(s[2] == '\u2192 2' for s in shown), shown
    # ShowOverdueButton=0: no button, the menu item stays
    sk = overdue_skin(*tasks, ShowOverdueButton=0)
    try:
        m = sk.mock
        assert not m.shown('BtnOverdue') and m.opt('Rainmeter', 'ContextTitle16') == 'Move 2 tasks to today'
        sk.g.OverdueMove()
        assert m.opt('ToastTx', 'Text') == '2 tasks moved to today'
        sk.check_clean()
    finally:
        sk.close()


def test_overdue_button_appears_on_a_new_day():
    sk = overdue_skin(('a', '20270303'))
    try:
        m = sk.mock
        assert not m.shown('BtnOverdue') and m.opt('Rainmeter', 'ContextTitle16') == 'No overdue tasks'
        sk.at(2027, 3, 4, 8, 0, 0)
        sk.g.Update()
        assert m.shown('BtnOverdue') and m.opt('BtnOverdueTxt', 'Text') == 'Move to today (1)'
        sk.g.OverdueMove()
        sk.at(2027, 3, 4, 8, 0, 9)
        sk.g.Tick()
        assert task_params(sk)[-1].endswith('task=a&due=2027-03-04'), task_params(sk)
        sk.check_clean()
    finally:
        sk.close()


def prio_ics(*tasks):
    """A tasks feed of Wednesday 3 March 2027: (id, notes or None[, status])."""
    out = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'X-WR-CALNAME:Google Tasks', 'X-WC-VERSION:3',
           'X-WC-LIST;ID=L1;DEFAULT=1:My Tasks']
    for task in tasks:
        tid, notes = task[0], task[1]
        out += ['BEGIN:VEVENT', 'UID:%s@tasks.google.com' % tid, 'DTSTAMP:20270301T080000Z',
                'DTSTART;VALUE=DATE:20270303', 'SUMMARY:%s' % tid,
                'X-WC-TASK:%s' % (task[2] if len(task) > 2 else 'NEEDS-ACTION'),
                'X-WC-TASKLIST:L1', 'X-WC-TASKID:%s' % tid]
        if notes:
            out += ['DESCRIPTION:' + notes.replace('\n', '\\n')]
        out += ['END:VEVENT']
    return '\r\n'.join(out + ['END:VCALENDAR', ''])


def prio_skin(*tasks, **kw):
    kw.setdefault('IcalUrl3', SCRIPT_URL)
    sk = Skin(**kw)
    with open(os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics'), 'w', encoding='utf-8', newline='') as f:
        f.write(prio_ics(*tasks))
    sk.start(2027, 3, 3, 8)
    return sk


def chip_of(sk, title):
    return [v for k, v in sk.all_day().items() if k.endswith(title)][0]


HIGH_DOT = 'Ellipse 11,10,5.5 | Fill Color 217,48,37,255'
MED_DOT = 'Ellipse 11,10,5.5 | Fill Color 242,153,0,255'


def test_priority_is_read_from_the_notes_and_orders_the_tasks():
    sk = prio_skin(('aaa', None), ('bbb', 'capitoli 1-3\n[P2]'), ('ccc', '[P1]'), ('ddd', 'testo [P1] nel mezzo'),
                   ('eee', 'fatto\n[P1]', 'COMPLETED'), ('fff', 'x\n[p1]  '), AllDayRows=8)
    try:
        m, g = sk.mock, sk.g
        # High first, then medium, then the others; a completed one is not important any more
        rows = sorted(((k, v) for k, v in sk.all_day().items() if not k.startswith('All day')),
                      key=lambda kv: int(m.opt('ADBg%d' % kv[1], 'Y')))
        assert [k.split(' ', 1)[1] for k, _ in rows] == ['ccc', 'fff', 'bbb', 'aaa', 'ddd', 'eee'], rows
        # A coloured dot over the circle; the others keep the invisible button
        assert m.opt('ADChk%d' % chip_of(sk, 'ccc'), 'Shape').startswith(HIGH_DOT)
        assert m.opt('ADChk%d' % chip_of(sk, 'bbb'), 'Shape').startswith(MED_DOT)
        for title in ('aaa', 'ddd', 'eee'):
            assert m.opt('ADChk%d' % chip_of(sk, title), 'Shape').endswith('Fill Color 0,0,0,1 | StrokeWidth 0'), title
        # The hover keeps the colour
        assert '217,48,37,255' in m.opt('ADChk%d' % chip_of(sk, 'ccc'), 'MouseOverAction')
        # The marker never shows: tooltip, details, and the text inside a sentence stays
        tip = sk.tip('ADBg%d' % chip_of(sk, 'bbb'))
        assert 'capitoli 1-3' in tip and '[P2]' not in tip and 'Medium priority' in tip
        assert 'High priority' in sk.tip('ADBg%d' % chip_of(sk, 'ccc'))
        assert 'High priority' not in sk.tip('ADBg%d' % chip_of(sk, 'eee'))
        assert 'nel mezzo' in sk.tip('ADBg%d' % chip_of(sk, 'ddd'))
        assert 'priority' not in sk.tip('ADBg%d' % chip_of(sk, 'ddd')).lower()
        sk.check_clean()
    finally:
        sk.close()


def test_priority_click_in_the_details_card_and_refusal():
    sk = prio_skin(('aaa', 'note mie'), ('bbb', None), AllDayRows=8)
    try:
        m, g = sk.mock, sk.g
        base = '-s -f -L -m 30 ' + SCRIPT_URL + '?action=edittask&list=L1&task=%s&notes=%s'
        texts = open_card(sk, 'ADBg%d' % chip_of(sk, 'aaa'))
        assert 'No priority' in texts
        # None -> medium: at once on screen, the notes keep their text, the card stays open
        run_action(sk, m.opt(card_el(sk, 'No priority'), 'LeftMouseUpAction'))
        assert 'Medium priority' in card_texts(sk) and m.shown('CrCard')
        assert m.opt('ADChk%d' % chip_of(sk, 'aaa'), 'Shape').startswith(MED_DOT)
        assert task_params(sk) == [base % ('aaa', 'note%20mie%0A%5BP2%5D')], task_params(sk)
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        # Medium -> high -> none: the notes go back to what they were
        g.ItemPrio()
        g.TaskResult()
        assert task_params(sk)[-1] == base % ('aaa', 'note%20mie%0A%5BP1%5D')
        assert 'High priority' in card_texts(sk)
        g.ItemPrio()
        g.TaskResult()
        assert task_params(sk)[-1] == base % ('aaa', 'note%20mie')
        assert m.opt('ADChk%d' % chip_of(sk, 'aaa'), 'Shape').endswith('Fill Color 0,0,0,1 | StrokeWidth 0')
        g.CardClose()
        # Google refuses: the task goes back as it was
        open_card(sk, 'ADBg%d' % chip_of(sk, 'bbb'))
        g.ItemPrio()
        assert task_params(sk)[-1] == base % ('bbb', '%5BP2%5D')
        assert m.opt('ADChk%d' % chip_of(sk, 'bbb'), 'Shape').startswith(MED_DOT)
        m.measure_values['MeasureTaskAction'] = 'ERROR Forbidden'
        g.TaskResult()
        assert m.opt('ADChk%d' % chip_of(sk, 'bbb'), 'Shape').endswith('Fill Color 0,0,0,1 | StrokeWidth 0')
        assert g._WC.LANGS.en.taskError in m.opt('TbSync', 'Text')
        sk.check_clean()
    finally:
        sk.close()


def test_priority_stays_until_the_feed_shows_it():
    sk = prio_skin(('aaa', None), AllDayRows=8)
    try:
        m, g = sk.mock, sk.g
        feed = os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics')
        open_card(sk, 'ADBg%d' % chip_of(sk, 'aaa'))
        g.ItemPrio()
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        g.CardClose()
        # A download from before the change does not undo it
        with open(feed, 'a', encoding='utf-8', newline='') as f:
            f.write('\r\n')
        g.Reload(3)
        assert m.opt('ADChk%d' % chip_of(sk, 'aaa'), 'Shape').startswith(MED_DOT)
        with open(feed, 'w', encoding='utf-8', newline='') as f:
            f.write(prio_ics(('aaa', '[P2]')))
        g.Reload(3)
        assert m.opt('ADChk%d' % chip_of(sk, 'aaa'), 'Shape').startswith(MED_DOT)
        sk.check_clean()
    finally:
        sk.close()


def test_priority_in_the_edit_and_create_forms():
    sk = prio_skin(('aaa', 'note\n[P1]'), AllDayRows=8)
    try:
        m, g = sk.mock, sk.g
        base = '-s -f -L -m 30 ' + SCRIPT_URL + '?action=edittask&list=L1&task=aaa'
        # Edit form: the picker shows it, the notes field shows them without the marker
        open_card(sk, 'ADBg%d' % chip_of(sk, 'aaa'))
        g.ItemEdit()
        texts = card_texts(sk)
        assert any(s.startswith('High priority') for s in texts) and 'note' in texts, texts
        assert not any('[P1]' in s for s in texts), texts
        # Only the title changes: the notes are not sent
        g.CardCycle('prio', 0)
        assert g._WC.edit.card.prio == 1 and g._WC.edit.card.orig.prio == 1
        # The picker's list: none, medium, high, with the title of the picker
        g.CardMenu('prio')
        texts = card_texts(sk)
        assert 'Priority' in texts and 'No priority' in texts and 'Medium priority' in texts, texts
        g.CardPick(2)
        assert g._WC.edit.card.prio == 2
        # New notes keep the priority
        g._WC.edit.card.notes = 'altre'
        g.ItemSave('one')
        assert task_params(sk) == [base + '&notes=altre%0A%5BP2%5D'], task_params(sk)
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        assert m.opt('ADChk%d' % chip_of(sk, 'aaa'), 'Shape').startswith(MED_DOT)
        # Notes unchanged and priority unchanged: nothing about them is sent
        n = len(task_params(sk))
        open_card(sk, 'ADBg%d' % chip_of(sk, 'aaa'))
        g.ItemEdit()
        g.ItemSave('one')
        assert len(task_params(sk)) == n, task_params(sk)
        # Create: a task with only a priority
        g.CreateAllDay(2)
        c = g._WC.edit.card
        assert c.prio == 0 and c.type == 'task'
        assert any(s.startswith('No priority') for s in card_texts(sk))
        c.title = 'nuovo'
        g.CardCycle('prio', 2)
        assert c.prio == 1
        g.CreateSave()
        assert task_params(sk)[-1].endswith('&title=nuovo&due=2027-03-03&notes=%5BP1%5D'), task_params(sk)
        # (shown at once, first of the day)
        rows = sorted(sk.all_day().items(), key=lambda kv: int(m.opt('ADBg%d' % kv[1], 'Y')))
        assert rows[0][0].endswith('nuovo'), rows
        sk.check_clean()
    finally:
        sk.close()


def test_priority_duplicate_and_older_script():
    sk = prio_skin(('aaa', '[P1]'), AllDayRows=8)
    try:
        g = sk.g
        open_card(sk, 'ADBg%d' % chip_of(sk, 'aaa'))
        g.ItemDuplicate()
        assert g._WC.edit.card.prio == 1 and g._WC.edit.card.notes == ''
        sk.check_clean()
    finally:
        sk.close()
    # A script older than notes: no choice of priority anywhere
    sk = Skin(feeds={3: 'tasks.ics'})
    try:
        sk.start(2027, 3, 3, 12)
        i = task_chip(sk)
        texts = open_card(sk, 'ADBg%d' % i)
        assert not any('priority' in s.lower() for s in texts), texts
        sk.check_clean()
    finally:
        sk.close()


def test_priority_marks_of_timed_tasks_and_the_month_view():
    ghost = EDIT_ICS.replace('END:VCALENDAR\r\n', (
        "BEGIN:VEVENT\r\nUID:ghost1@google.com\r\nDTSTART:20270303T140000Z\r\nDTEND:20270303T150000Z\r\n"
        "SUMMARY:aaa\r\nCLASS:PRIVATE\r\nTRANSP:TRANSPARENT\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"))
    sk = Skin(IcalUrl3=SCRIPT_URL)
    try:
        with open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='') as f:
            f.write(ghost)
        with open(os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics'), 'w', encoding='utf-8', newline='') as f:
            f.write(prio_ics(('aaa', '[P1]'), ('bbb', '[P2]')))
        sk.start(2027, 3, 3, 8)
        m, g = sk.mock, sk.g
        # A task at its time: a strip at the left edge; another event none
        i = event_meter(sk, '○ aaa')
        assert m.opt('EvBg%d' % i, 'Shape2').endswith('Fill Color 217,48,37,255 | StrokeWidth 0')
        j = event_meter(sk, 'Lezione')
        assert m.opt('EvBg%d' % j, 'Shape2') == 'Rectangle 0,0,1,1 | Fill Color 0,0,0,0 | StrokeWidth 0'
        # Month view: the border of a chip, the dot of a line
        g.SetView('month')
        shapes = [v for (meter, opt), v in m.options.items() if meter.startswith('MShp') and opt.startswith('Shape')]
        assert any('Stroke Color 242,153,0,255' in s for s in shapes), shapes
        assert any(s.startswith('Ellipse 10,') and 'Fill Color 217,48,37,255' in s for s in shapes), shapes
        sk.check_clean()
    finally:
        sk.close()


def test_narrow_toolbar_keeps_the_minimize_button():
    # The smallest skin: the range takes short month names, then the app title goes
    for view, ymd, title, app in (('day', (2026, 10, 30), 'Oct 30, 2026', True),
                                  ('3day', (2026, 12, 31), 'Dec 2026 – Jan 2027', False),
                                  ('week', (2027, 3, 3), 'March 2027', True)):
        sk = Skin(Width=800, ShowMinimizeButton=1)
        try:
            sk.start(*ymd, 12)
            sk.g.SetView(view)
            m = sk.mock
            assert m.shown('BtnMini'), view
            assert m.opt('TbTitle', 'Text') == title, (view, m.opt('TbTitle', 'Text'))
            assert m.shown('CalAppTitle') == app, view
            right = int(m.opt('TbTitle', 'X')) + len(title) * 16 * 4 / 3 * 0.52
            assert right + 16 <= int(m.opt('ViewSegBg', 'X')), (view, right)
            assert int(m.opt('ViewSegBg', 'X')) + 8 <= int(m.opt('BtnMini', 'X')), view
            sk.check_clean()
        finally:
            sk.close()
    # A wide skin keeps the long names and the app title
    sk = Skin(Width=1400, ShowMinimizeButton=1)
    try:
        sk.start(2026, 10, 30, 12)
        sk.g.SetView('day')
        assert sk.mock.opt('TbTitle', 'Text') == 'October 30, 2026' and sk.mock.shown('CalAppTitle')
    finally:
        sk.close()
    # Even narrower with a problem: the notice stays, the time goes
    sk = Skin(Width=800, ShowMinimizeButton=0)
    try:
        sk.start(2027, 3, 3, 12)
        sk.g.Reload(1)
        assert sk.mock.opt('TbSync', 'Text') == ''  # (no room for the time)
        sk.g.NetError(1)
        sk.g.Update()
        assert sk.mock.opt('TbSync', 'Text') == 'offline', sk.mock.opt('TbSync', 'Text')
        assert not sk.mock.shown('TbWeek')
        sk.check_clean()
    finally:
        sk.close()


def test_sizes_from_the_context_menu():
    sk = Skin(WORKAREAX='0', WORKAREAY='0', WORKAREAWIDTH='1536', WORKAREAHEIGHT='816',
              CURRENTCONFIGX='100', CURRENTCONFIGY='0')
    try:
        sk.start(2027, 3, 3, 12)
        m, g = sk.mock, sk.g
        ini = open(INI_FILE, encoding='utf-8').read()
        for k in range(1, len(g._WC.LANGS.en.ctx) + 1):
            key = 'ContextTitle' if k == 1 else 'ContextTitle%d' % k
            assert m.opt('Rainmeter', key) == g._WC.LANGS.en.ctx[k], key
            assert re.search(r'^ContextAction%s=' % ('' if k == 1 else k), ini, re.M), k
        assert len(g._WC.LANGS.en.ctx) == len(g._WC.LANGS.it.ctx)
        assert m.opt('Rainmeter', 'ContextTitle13') == 'Original size (from the settings)'

        g.SetSize('small')  # 55% of the work area, where the skin is
        assert m.opt('BG', 'Shape').startswith('Rectangle 0,0,844,448,')
        assert not [b for b in m.bangs if b[0] == '!Move']
        g.SetSize('large')  # 95%: moved left to stay on the work area
        assert m.opt('BG', 'Shape').startswith('Rectangle 0,0,1459,775,')
        assert ['!Move', 77, 0] in m.bangs
        g.SetSize('bogus')
        assert m.opt('BG', 'Shape').startswith('Rectangle 0,0,1459,775,')

        # Original size: Width / Height leave Private.inc, the rest stays; then a refresh
        private = os.path.join(sk.dir, '@Resources', 'Private.inc')
        open(private, 'wb').write(b'[Variables]\r\nIcalUrl1=https://x\r\nView=week\r\nWidth=1459\r\n'
                                  b'Height=775\r\nTasksToken=abc\r\n')
        g.ResetSize()
        assert open(private, 'rb').read() == b'[Variables]\r\nIcalUrl1=https://x\r\nView=week\r\nTasksToken=abc\r\n'
        assert m.bangs[-1] == ['!Refresh']
        sk.check_clean()
    finally:
        sk.close()


def done_rows(sk, col=2):
    """The all-day rows of a day column, top to bottom, as [(text, meter index)]."""
    m = sk.mock
    rows = [(int(m.opt('ADBg%d' % i, 'Y')), m.opt('ADTx%d' % i, 'Text'), i) for i in range(1, 71)
            if m.shown('ADTx%d' % i) and int((int(m.opt('ADBg%d' % i, 'X')) - 64) // DAY_W) == col]
    return [(t, i) for _, t, i in sorted(rows) if not t.startswith('All day')]


def done_texts(sk, col=2):
    return [t for t, _ in done_rows(sk, col)]


def done_i(sk, text, col=2):
    return dict(done_rows(sk, col))[text]


def test_scrolled_all_day_rows_are_real_tasks():
    # A day that does not fit even expanded: the rows scroll, and the tasks reached that way
    # are checked, opened and folded like the others
    opened = [('o%02d' % k, None) for k in range(1, 13)]
    sk = prio_skin(*opened, ('x', None, 'COMPLETED'), ('y', None, 'COMPLETED'), CompletedTasks='count')
    try:
        m, g = sk.mock, sk.g
        g.ExpandAllDay()
        more = done_i(sk, '+4 more')
        run_action(sk, m.opt('ADBg%d' % more, 'LeftMouseUpAction'))
        rows = done_texts(sk)
        assert rows == ['○ o%02d' % k for k in range(3, 13)], rows
        # The circle of the last one marks that task, not the one the row had before
        i = done_i(sk, '○ o12')
        assert m.shown('ADChk%d' % i) and sk.tip('ADChk%d' % i) == 'Mark complete'
        assert sk.lua.eval('_WC.edit.items.ad[%d].it.title' % i) == 'o12'
        m.bangs.clear()
        run_action(sk, m.opt('ADChk%d' % i, 'LeftMouseUpAction'))
        sent = [b for b in m.bangs if b[:3] == ['!SetOption', 'MeasureTaskAction', 'Parameter']]
        assert len(sent) == 1 and 'action=complete' in sent[0][3], sent
        # Completed, it joins the line: one item less, the place is kept within the end
        rows = done_texts(sk)
        assert len(rows) == 10 and '○ o12' not in rows and rows[-1] == '○ o11', rows
        # The details of a scrolled row are its own task
        j = done_i(sk, '○ o11')
        assert sk.lua.eval('_WC.edit.items.ad[%d].it.title' % j) == 'o11'
        # Up to the top, where the line of the completed ones is, and open it
        zones = [z for z in range(7) if m.opt('CrAdZone%d' % z, 'MouseScrollUpAction')]
        assert zones == [2], zones
        for _ in range(5):
            run_action(sk, m.opt('CrAdZone2', 'MouseScrollUpAction'))
        rows = done_texts(sk)
        assert rows[0] == '✓ 3 completed' and rows[-1] == '+3 more', rows
        run_action(sk, m.opt('ADBg%d' % done_i(sk, '✓ 3 completed'), 'LeftMouseUpAction'))
        rows = done_texts(sk)
        assert rows[:4] == ['✓ 3 completed', '✓ o12', '✓ x', '✓ y'] and rows[-1] == '+6 more', rows
        # Another view and back, then a week without a busy day: nothing to scroll there
        g.ShiftWeek(1)
        assert not any(m.opt('CrAdZone%d' % z, 'MouseScrollUpAction') for z in range(7))
        assert all(m.opt('CrAdZone%d' % z, 'Shape2') == '' for z in range(7))
        g.ShiftWeek(-1)
        g.SetView('month')
        g.AdScroll(sk.lua.eval('next(_WC.edit.adMax)') or 0, 1)   # nothing to scroll in the month
        g.SetView('week')
        sk.check_clean()
    finally:
        sk.close()


def test_all_day_rows_scroll_when_the_band_cannot_grow():
    # A band that cannot grow (AllDayRatio): "+N more" scrolls without expanding
    opened = [('o%02d' % k, None) for k in range(1, 7)]
    sk = prio_skin(*opened, AllDayRatio=0.3, Height=440)
    try:
        m = sk.mock
        assert done_texts(sk) == ['○ o01', '○ o02', '+4 more'], done_texts(sk)
        act = m.opt('ADBg%d' % done_i(sk, '+4 more'), 'LeftMouseUpAction')
        assert 'AdScroll(' in act, act
        run_action(sk, act)
        assert done_texts(sk) == ['○ o04', '○ o05', '○ o06'], done_texts(sk)
        assert not m.shown('AdCollapse')
        run_action(sk, m.opt('CrAdZone2', 'MouseScrollUpAction'))
        assert done_texts(sk) == ['○ o03', '○ o04', '+2 more'], done_texts(sk)
        sk.check_clean()
    finally:
        sk.close()


def test_completed_tasks_count_line():
    sk = prio_skin(('aaa', None), ('ccc', None, 'COMPLETED'), ('bbb', 'x\n[P1]', 'COMPLETED'),
                   ('ddd', None, 'COMPLETED'), CompletedTasks='count')
    try:
        m, g = sk.mock, sk.g
        assert done_texts(sk) == ['○ aaa', '✓ 3 completed'], done_texts(sk)
        i = done_i(sk, '✓ 3 completed')
        # The titles in the tooltip, sorted; pale like a completed task, not struck
        assert sk.tip('ADBg%d' % i) == ('✓ bbb#CRLF#✓ ccc#CRLF#✓ ddd#CRLF##CRLF#Click: show them'), sk.tip('ADBg%d' % i)
        assert m.opt('ADTx%d' % i, 'InlineSetting') == ''
        assert m.opt('ADBg%d' % i, 'Shape') != m.opt('ADBg%d' % done_i(sk, '○ aaa'), 'Shape')
        # It is no item: no check button, no card, no dragging, no card for its meter
        assert not m.shown('ADChk%d' % i)
        assert m.opt('ADBg%d' % i, 'RightMouseUpAction') == ''
        assert m.opt('ADBg%d' % i, 'LeftMouseDownAction') == NO_DRAG
        g.ItemCard('ad', i)
        assert not m.shown('CrCard')
        # A click shows the tasks in the day, as they are, and they can be reopened
        run_action(sk, m.opt('ADBg%d' % i, 'LeftMouseUpAction'))
        assert done_texts(sk) == ['○ aaa', '✓ 3 completed', '✓ bbb', '✓ ccc', '✓ ddd'], done_texts(sk)
        i = done_i(sk, '✓ 3 completed')
        assert sk.tip('ADBg%d' % i).endswith('#CRLF##CRLF#Click: hide them')
        b = done_i(sk, '✓ bbb')
        assert m.opt('ADTx%d' % b, 'InlineSetting') == 'Strikethrough' and m.shown('ADChk%d' % b)
        g.ToggleTask(b)
        assert 'action=reopen' in task_params(sk)[-1]
        # (open again, its high priority counts again: first of the day)
        assert done_texts(sk)[:3] == ['○ bbb', '○ aaa', '✓ 2 completed'], done_texts(sk)
        run_action(sk, m.opt('ADBg%d' % done_i(sk, '✓ 2 completed'), 'LeftMouseUpAction'))
        assert done_texts(sk) == ['○ bbb', '○ aaa', '✓ 2 completed'], done_texts(sk)
        # Completing a task folds it at once
        g.ToggleTask(done_i(sk, '○ aaa'))
        assert done_texts(sk) == ['○ bbb', '✓ 3 completed'], done_texts(sk)
        sk.check_clean()
    finally:
        sk.close()


def test_completed_tasks_count_line_goes_with_the_last_one():
    sk = prio_skin(('aaa', None, 'COMPLETED'), CompletedTasks='count')
    try:
        m, g = sk.mock, sk.g
        assert done_texts(sk) == ['✓ 1 completed']
        run_action(sk, m.opt('ADBg%d' % done_i(sk, '✓ 1 completed'), 'LeftMouseUpAction'))
        g.ToggleTask(done_i(sk, '✓ aaa'))
        assert done_texts(sk) == ['○ aaa']
        assert not sk.lua.eval('next(_WC.edit.doneOpen)')
        # Done again: the line, closed
        g.ToggleTask(done_i(sk, '○ aaa'))
        assert done_texts(sk) == ['✓ 1 completed']
        sk.check_clean()
    finally:
        sk.close()


def test_completed_tasks_on_a_busy_day():
    opened = [('o%02d' % k, None) for k in range(1, 13)]
    sk = prio_skin(*opened, ('x', None, 'COMPLETED'), ('y', None, 'COMPLETED'), CompletedTasks='count')
    try:
        m, g = sk.mock, sk.g
        # The line would be lost behind "+N more", and costs no row: it says it there
        assert done_texts(sk) == ['○ o01', '○ o02', '+10 more · ✓ 2'], done_texts(sk)
        more = done_i(sk, '+10 more · ✓ 2')
        tip = sk.tip('ADBg%d' % more)
        assert '○ o03#CRLF#' in tip and '#CRLF#✓ x#CRLF#✓ y#CRLF##CRLF#Click: show all' in tip, tip
        # Expanded, still not everything fits: the line goes first, to be clicked
        g.ExpandAllDay()
        rows = done_texts(sk)
        assert len(rows) == 10 and rows[0] == '✓ 2 completed' and rows[1] == '○ o01', rows
        assert rows[-1] == '+4 more', rows
        # ... and the tasks it shows follow it
        run_action(sk, m.opt('ADBg%d' % done_i(sk, '✓ 2 completed'), 'LeftMouseUpAction'))
        rows = done_texts(sk)
        assert rows[:4] == ['✓ 2 completed', '✓ x', '✓ y', '○ o01'] and rows[-1] == '+6 more', rows
        # Hidden again, the same place; collapsed, back in "+N more"
        run_action(sk, m.opt('ADBg%d' % done_i(sk, '✓ 2 completed'), 'LeftMouseUpAction'))
        assert done_texts(sk)[:2] == ['✓ 2 completed', '○ o01']
        g.CollapseAllDay()
        assert done_texts(sk)[-1] == '+10 more · ✓ 2'
        sk.check_clean()
    finally:
        sk.close()


def test_completed_tasks_get_the_rows_they_need_on_that_day_only():
    sk = prio_skin(('aaa', None), ('bbb', None), ('c', None, 'COMPLETED'), ('d', None, 'COMPLETED'),
                   ('e', None, 'COMPLETED'), CompletedTasks='count', AllDayRows=3)
    try:
        m = sk.mock
        run_action(sk, m.opt('ADBg%d' % done_i(sk, '✓ 3 completed'), 'LeftMouseUpAction'))
        assert done_texts(sk) == ['○ aaa', '○ bbb', '✓ 3 completed', '✓ c', '✓ d', '✓ e'], done_texts(sk)
        # (the band grew by itself: no arrow to collapse it, the line does it)
        assert not m.shown('AdCollapse')
        run_action(sk, m.opt('ADBg%d' % done_i(sk, '✓ 3 completed'), 'LeftMouseUpAction'))
        assert done_texts(sk) == ['○ aaa', '○ bbb', '✓ 3 completed']
        sk.check_clean()
    finally:
        sk.close()


def test_completed_tasks_hide_and_titles():
    tasks = (('aaa', None), ('b', None, 'COMPLETED'), ('c', None, 'COMPLETED'), ('d', None, 'COMPLETED'))
    sk = prio_skin(*tasks, CompletedTasks='hide')
    try:
        g = sk.g
        assert done_texts(sk) == ['○ aaa']
        g.ToggleTask(done_i(sk, '○ aaa'))
        assert done_texts(sk) == []
        sk.check_clean()
    finally:
        sk.close()
    # Titles: as always, but after the open ones ...
    sk = prio_skin(('zzz', None), ('a', None, 'COMPLETED'), ('mmm', None), CompletedTasks='titles')
    try:
        assert done_texts(sk) == ['○ mmm', '○ zzz', '✓ a'], done_texts(sk)
        sk.check_clean()
    finally:
        sk.close()
    # ... and "+N more" tells them apart
    sk = prio_skin(('a', None), ('b', None), ('c', None), ('d', None, 'COMPLETED'), ('e', None, 'COMPLETED'),
                   CompletedTasks='titles')
    try:
        assert done_texts(sk) == ['○ a', '○ b', '+1 more · ✓ 2'], done_texts(sk)
        sk.check_clean()
    finally:
        sk.close()
    # Only completed tasks behind it: just that
    sk = prio_skin(('a', None), ('b', None, 'COMPLETED'), ('c', None, 'COMPLETED'), ('d', None, 'COMPLETED'),
                   ('e', None, 'COMPLETED'), CompletedTasks='titles')
    try:
        assert done_texts(sk) == ['○ a', '✓ b', '✓ 3 completed'], done_texts(sk)
        sk.check_clean()
    finally:
        sk.close()
    # Anything else in the setting: the default
    sk = prio_skin(*tasks, CompletedTasks='boh')
    try:
        assert done_texts(sk) == ['○ aaa', '✓ 3 completed']
        sk.check_clean()
    finally:
        sk.close()
    assert read_vars(SETTINGS_FILE)['CompletedTasks'] == 'count'


def test_completed_tasks_with_a_time():
    for mode, chip in (('count', True), ('hide', False)):
        sk = edit_skin(CompletedTasks=mode)
        try:
            m, g = sk.mock, sk.g
            open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8',
                 newline='').write(GHOST_ICS)
            g.Reload(1)
            # Off the hours, and the free event of Google's address does not come back in its place
            assert not event_meters(sk, '✓ Eserci') and not event_meters(sk, 'Esercizi')
            assert ('✓ 1 completed' in done_texts(sk, 1)) == chip, done_texts(sk, 1)
            if chip:
                i = done_i(sk, '✓ 1 completed', 1)
                h = clock_of(utc(2027, 3, 2, 9))
                assert sk.tip('ADBg%d' % i).startswith(h + ' ✓ Esercizi, parte 2#CRLF#'), sk.tip('ADBg%d' % i)
                # A click puts it back at its time
                run_action(sk, m.opt('ADBg%d' % i, 'LeftMouseUpAction'))
                assert list(event_meters(sk, '✓ Eserci')) == [1]
                assert done_texts(sk, 1) == ['✓ 1 completed'], done_texts(sk, 1)
            sk.check_clean()
        finally:
            sk.close()


def test_completed_tasks_do_not_keep_the_hours_of_an_empty_day():
    def hours(mode):
        sk = edit_skin(CompletedTasks=mode, HideEmptyHours=1)
        try:
            with open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='') as f:
                f.write('BEGIN:VCALENDAR\r\nVERSION:2.0\r\n'
                        'BEGIN:VEVENT\r\nUID:ghost2@google.com\r\nDTSTART:20270302T160000Z\r\n'
                        'DTEND:20270302T163000Z\r\nSUMMARY:Esercizi\\, parte 2\r\nTRANSP:TRANSPARENT\r\n'
                        'END:VEVENT\r\nEND:VCALENDAR\r\n')
            sk.g.Reload(1)
            sk.check_clean()
            return sk.lua.eval('_WC.edit.compact.hours')
        finally:
            sk.close()
    # The evening task widens the hours only where it is drawn
    assert hours('titles') > hours('count') == hours('hide')


def test_completed_tasks_in_the_month():
    sk = prio_skin(('aaa', None), ('b', None, 'COMPLETED'), ('c', None, 'COMPLETED'), CompletedTasks='count',
                   View='month')
    try:
        m, g = sk.mock, sk.g
        mar3 = epoch_day(2027, 3, 3)
        lines = [l for l in month_lines(sk) if l[0] == 3]
        # (last of the cell, after the day's timed events of the fixture)
        assert lines[0][1] == '○ aaa' and lines[-1][1] == '✓ 2 completed', lines
        chip = lines[-1][2]
        assert sk.tip(chip).startswith('✓ b#CRLF#✓ c#CRLF##CRLF#Click: open this day'), sk.tip(chip)
        assert m.opt(chip, 'RightMouseUpAction') == ''
        assert m.opt(chip, 'LeftMouseDownAction') == NO_DRAG
        # A click opens the day, with them
        run_action(sk, m.opt(chip, 'LeftMouseUpAction'))
        assert done_texts(sk, 0) == ['○ aaa', '✓ 2 completed', '✓ b', '✓ c'], done_texts(sk, 0)
        # Back in the month: one line again
        g.SetView('month')
        assert [l[1] for l in month_lines(sk) if l[0] == 3][-1] == '✓ 2 completed'
        assert '✓ b' not in [l[1] for l in month_lines(sk)]
        sk.check_clean()
    finally:
        sk.close()
    # After the timed events, also in a small cell
    sk = edit_skin(CompletedTasks='count', View='month', Height=500)
    try:
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(GHOST_ICS)
        sk.g.Reload(1)
        lines = [l for l in month_lines(sk) if l[0] == 2]
        assert lines[-1][1] == '✓ 1 completed' or '· ✓ 1' in lines[-1][1], lines
        sk.check_clean()
    finally:
        sk.close()


def test_completed_tasks_italian():
    sk = prio_skin(('a', None, 'COMPLETED'), ('b', None, 'COMPLETED'), ('c', None), Language='it',
                   CompletedTasks='count')
    try:
        assert done_texts(sk) == ['○ c', '✓ 2 completate'], done_texts(sk)
        assert sk.tip('ADBg%d' % done_i(sk, '✓ 2 completate')).endswith('Clic: mostrale')
        sk.g.ToggleTask(done_i(sk, '○ c'))
        assert done_texts(sk) == ['✓ 3 completate']
        sk.check_clean()
    finally:
        sk.close()
    sk = prio_skin(('a', None, 'COMPLETED'), Language='it', CompletedTasks='count')
    try:
        assert done_texts(sk) == ['✓ 1 completata']
        sk.check_clean()
    finally:
        sk.close()


def test_a_skin_dragged_under_the_taskbar_comes_back_above_it():
    # KeepOnScreen stops at the screen (864 high), the work area ends at the taskbar (816)
    sk = Skin(WORKAREAX='0', WORKAREAY='0', WORKAREAWIDTH='1536', WORKAREAHEIGHT='816',
              SCREENAREAX='0', SCREENAREAY='0', SCREENAREAWIDTH='1536', SCREENAREAHEIGHT='864',
              CURRENTCONFIGX='100', CURRENTCONFIGY='0')
    try:
        sk.start(2027, 3, 3, 12)
        m, g = sk.mock, sk.g
        W, H = int(m.vars['Width']), int(m.vars['Height'])
        g.KeepInWorkArea()
        assert not [b for b in m.bangs if b[0] == '!Move']
        # Dropped with its bottom under the taskbar: back when the drag ends (the ZOrder
        # helper calls KeepInWorkArea), or by Update
        m.vars['CURRENTCONFIGY'] = str(864 - H)
        g.KeepInWorkArea()
        assert ['!Move', 100, 816 - H] in m.bangs
        m.bangs.clear()
        m.vars['CURRENTCONFIGX'] = str(1536 - W + 30)
        g.Update()
        assert ['!Move', 1536 - W, 816 - H] in m.bangs
        # On another monitor (its centre off this screen) it stays where it was put
        m.bangs.clear()
        m.vars['CURRENTCONFIGX'], m.vars['CURRENTCONFIGY'] = '1700', '900'
        g.KeepInWorkArea()
        g.Update()
        assert not [b for b in m.bangs if b[0] == '!Move']
        sk.check_clean()
    finally:
        sk.close()


def tile_rows(m):
    """What the tile of the minimized skin lists: [(time, title)] and the notes."""
    out = []
    for name in ('MiniNote', 'MiniHdr'):
        if m.shown(name):
            out.append((name, int(m.opt(name, 'Y')), m.opt(name, 'Text')))
    for k in range(1, 6):
        if m.shown('MiniTl%d' % k):
            out.append((m.opt('MiniTm%d' % k, 'Text'), int(m.opt('MiniTl%d' % k, 'Y')), m.opt('MiniTl%d' % k, 'Text')))
    return [(a, c) for a, _, c in sorted(out, key=lambda r: r[1])]


def test_minimize_to_a_tile_and_back():
    sk = Skin(WORKAREAX='0', WORKAREAY='0', WORKAREAWIDTH='1536', WORKAREAHEIGHT='816',
              CURRENTCONFIGX='100', CURRENTCONFIGY='0', MiniEvents='3', ShowMinimizeButton='1')
    try:
        sk.start(2027, 3, 3, 12)  # Wednesday: "Ending soon" 11:30-12:30, "Late dinner" 22:00
        m, g = sk.mock, sk.g
        private = os.path.join(sk.dir, '@Resources') + os.sep + 'Private.inc'
        W, H = int(m.vars['Width']), int(m.vars['Height'])
        assert m.shown('BtnMini') and sk.tip('BtnMini').startswith('Minimize')
        assert 'Minimize()' in open(INI_FILE, encoding='utf-8').read().split('[BtnMini]')[1].split('\n\n')[0]
        assert m.opt('Rainmeter', 'ContextTitle17') == 'Minimize'
        shown_before = {k for k, v in m.visible.items() if v}
        g.TipOver('BtnMini')
        m.bangs.clear()
        g.Minimize()
        # The calendar's meters hidden, the tile shown; it takes the top right corner of the
        # calendar (the calendar is nearer the right edge of the work area)
        assert not [k for k in shown_before if m.shown(k)]
        assert m.shown('MiniBg') and m.opt('MiniDay', 'Text') == '3' and m.opt('MiniName', 'Text') == 'Wednesday'
        assert m.opt('MiniMonth', 'Text') == 'March 2027'
        assert tile_rows(m) == [('11:30', 'Ending soon'), ('22:00', 'Late dinner'), ('MiniHdr', 'Tomorrow'),
                                ('', 'All day 1')], tile_rows(m)
        assert m.opt('MiniTm1', 'FontWeight') == '700' and m.opt('MiniTm2', 'FontWeight') == '400'  # (now on)
        tw = 300
        th = int(re.match(r'Rectangle 0,0,300,(\d+),', m.opt('MiniBg', 'Shape')).group(1))
        assert ['!Move', 100 + W - tw, 0] in m.bangs, m.bangs
        # (hidden meters still count in the window's size by their place: all at 0, 0)
        assert ['!SetOptionGroup', 'Cal', 'X', 0] in m.bangs and ['!SetOptionGroup', 'Cal', 'Y', 0] in m.bangs
        title_x = m.opt('TbTitle', 'X')
        assert ['!WriteKeyValue', 'Variables', 'Minimized', 1, private] in m.bangs
        assert m.opt('Rainmeter', 'ContextTitle17') == 'Open the calendar'
        assert not m.shown('Tip')
        # Nothing of the calendar comes back meanwhile: updates, downloads, the wheel, hovering
        m.vars['CURRENTCONFIGX'] = str(100 + W - tw)
        m.bangs.clear()
        sk.at(2027, 3, 3, 12, 40)
        g.Update(); g.Reload(1); g.ScrollHours(1); g.SizeHover(1); g.GoToday()
        assert not [b for b in m.bangs if b[0] == '!ShowMeter' and not b[1].startswith('Mini')], m.bangs
        assert not [b for b in m.bangs if b[0] == '!SetOption' and b[2] in ('X', 'Y') and not b[1].startswith('Mini')]
        assert not [b for b in m.bangs if b[0] == '!Move']
        # "Ending soon" is over: the tile follows the time
        assert tile_rows(m)[0] == ('22:00', 'Late dinner'), tile_rows(m)
        redraws = len([b for b in m.bangs if b[0] == '!Redraw'])
        m.bangs.clear()
        g.Update()
        assert not [b for b in m.bangs if b[0] == '!Redraw'], 'an unchanged tile is not redrawn'
        assert redraws >= 1
        # A click on the tile: the calendar again, in its place
        m.bangs.clear()
        g.MiniRestore()
        assert not m.shown('MiniBg') and not m.shown('MiniTl1')
        assert m.shown('BG') and m.shown('EvBg1') and m.shown('TbTitle') and m.shown('BtnMini')
        assert ['!Move', 100, 0] in m.bangs, [b for b in m.bangs if b[0] == '!Move']
        assert ['!SetOption', 'TbTitle', 'X', title_x] in m.bangs  # (back in place)
        assert ['!WriteKeyValue', 'Variables', 'Minimized', 0, private] in m.bangs
        assert m.opt('Rainmeter', 'ContextTitle17') == 'Minimize'
        assert sk.tip('BtnMini').startswith('Minimize')
        assert m.shown('SzGrip')  # (the cursor is over it: SizeHover(1) came while minimized)
        # From the context menu, with the calendar in the bottom left: the tile there too
        m.vars['CURRENTCONFIGX'], m.vars['CURRENTCONFIGY'] = '0', '16'
        m.bangs.clear()
        g.MiniToggle()
        th = int(re.match(r'Rectangle 0,0,300,(\d+),', m.opt('MiniBg', 'Shape')).group(1))
        assert ['!Move', 0, 16 + H - th] in m.bangs, [b for b in m.bangs if b[0] == '!Move']
        # dragged to the top right corner, it opens from there, inside the work area
        m.vars['CURRENTCONFIGX'], m.vars['CURRENTCONFIGY'] = str(1536 - tw), '0'
        m.bangs.clear()
        g.MiniToggle()
        assert ['!Move', 1536 - W, 0] in m.bangs, [b for b in m.bangs if b[0] == '!Move']
        sk.check_clean()
    finally:
        sk.close()


def test_minimized_tile_contents_and_refresh():
    # Minimized=1 (Private.inc): the skin starts as the tile
    sk = Skin(Minimized='1', MiniEvents='2', WORKAREAX='0', WORKAREAY='0', WORKAREAWIDTH='1536',
              WORKAREAHEIGHT='1040', CURRENTCONFIGX='1200', CURRENTCONFIGY='800')
    try:
        sk.start(2027, 3, 3, 23)  # Wednesday 23:00: nothing else today
        m, g = sk.mock, sk.g
        assert m.shown('MiniBg') and not m.shown('BG') and not m.shown('EvBg1') and not m.shown('DayNum0')
        assert m.opt('Rainmeter', 'ContextTitle17') == 'Open the calendar'
        assert tile_rows(m) == [('MiniNote', 'Nothing else today'), ('MiniHdr', 'Tomorrow'),
                                ('', 'All day 1'), ('', 'All day 2')], tile_rows(m)
        # A tile in the bottom half grows upwards
        th = int(re.match(r'Rectangle 0,0,300,(\d+),', m.opt('MiniBg', 'Shape')).group(1))
        sk.at(2027, 3, 4, 0, 30)  # (a new day: "All day 1".. are today's, no header)
        m.bangs.clear()
        g.Update()
        th2 = int(re.match(r'Rectangle 0,0,300,(\d+),', m.opt('MiniBg', 'Shape')).group(1))
        assert m.opt('MiniDay', 'Text') == '4' and m.opt('MiniName', 'Text') == 'Thursday'
        assert tile_rows(m) == [('', 'All day 1'), ('', 'All day 2')], tile_rows(m)
        assert th2 < th and ['!Move', 1200, 800 + th - th2] in m.bangs, (th, th2, m.bangs)
        # Opens the calendar from the bottom right corner of the tile
        m.vars['CURRENTCONFIGY'] = str(800 + th - th2)
        m.bangs.clear()
        g.MiniRestore()
        for k in g._WC.edit.miniMeters.iniShown.values():
            assert ['!ShowMeter', k] in m.bangs, k
        W, H = int(m.vars['Width']), int(m.vars['Height'])
        assert ['!Move', 1200 + 300 - W, 800 + th - H] in m.bangs, [b for b in m.bangs if b[0] == '!Move']
        sk.check_clean()
    finally:
        sk.close()
    # MiniEvents=0: only the date; Italian
    sk = Skin(Minimized='1', MiniEvents='0', Language='it')
    try:
        sk.start(2027, 3, 3, 12)
        m = sk.mock
        assert m.opt('MiniName', 'Text') == 'Mercoledì' and m.opt('MiniMonth', 'Text') == 'Marzo 2027'
        assert tile_rows(sk.mock) == []
        assert m.opt('Rainmeter', 'ContextTitle17') == 'Apri il calendario'
        sk.check_clean()
    finally:
        sk.close()


def test_ini_lists_of_the_minimized_skin():
    meters = ini_meters()
    assert all(g in ('Cal', 'Mini') for g, _ in meters.values()), [k for k, (g, _) in meters.items() if not g]
    sk = Skin()
    try:
        mm = sk.g._WC.edit.miniMeters
        shown = sorted(mm.iniShown.values())
        assert shown == sorted(k for k, (g, hid) in meters.items() if g == 'Cal' and not hid), shown
        assert sorted(mm.meters.values()) == sorted(k for k, (g, _) in meters.items() if g == 'Mini')
        assert all(hid for k, (g, hid) in meters.items() if g == 'Mini')
    finally:
        sk.close()


def test_background_opacity():
    for pct, alpha in (('90', 230), ('0', 1), ('100', 255)):
        sk = Skin(BgOpacity=pct)
        try:
            sk.start(2027, 3, 3, 12)
            assert 'Fill Color 255,255,255,%d |' % alpha in sk.mock.opt('BG', 'Shape'), sk.mock.opt('BG', 'Shape')
            sk.g.SetView('month')
            assert 'Fill Color 255,255,255,%d |' % alpha in sk.mock.opt('BG', 'Shape')
            sk.check_clean()
        finally:
            sk.close()


def test_background_in_use_and_idle():
    sk = Skin(BgOpacity='100', IdleBgOpacity='80', IdleOpacity='100', IdleSeconds='2')
    try:
        m, g = sk.mock, sk.g
        sk.start(2027, 3, 3, 12)
        assert 'Fill Color 255,255,255,255 |' in m.opt('BG', 'Shape')
        # the cursor leaves: after IdleSeconds the background (only) goes to IdleBgOpacity
        assert ['[!Delay 2000][!CommandMeasure MeasureScript "IdleFade(1)"]'] in m.bangs
        m.bangs.clear()
        g.IdleFade(1)
        assert 'Fill Color 255,255,255,204 |' in m.opt('BG', 'Shape'), m.opt('BG', 'Shape')
        assert ['!UpdateMeter', 'BG'] in m.bangs and ['!Redraw'] in m.bangs
        assert not [b for b in m.bangs if b[0] == '!SetTransparency' or 'IdleFade' in b[0]]
        g.SetView('month')  # (a layout keeps it)
        assert 'Fill Color 255,255,255,204 |' in m.opt('BG', 'Shape')
        g.IdleHover(1)
        assert 'Fill Color 255,255,255,255 |' in m.opt('BG', 'Shape')
        # minimized: the tile too
        g.IdleHover(0)
        g.Minimize()
        g.IdleFade(3)
        assert 'Fill Color 255,255,255,204 |' in m.opt('MiniBg', 'Shape'), m.opt('MiniBg', 'Shape')
        g.IdleHover(1)
        assert 'Fill Color 255,255,255,255 |' in m.opt('MiniBg', 'Shape')
        sk.check_clean()
    finally:
        sk.close()


def test_idle_fade():
    sk = Skin(IdleOpacity='60', IdleSeconds='3')
    try:
        m, g = sk.mock, sk.g
        sk.start(2027, 3, 3, 12)
        fades = [b for b in m.bangs if 'IdleFade' in b[0]]
        assert fades == [['[!Delay 3000][!CommandMeasure MeasureScript "IdleFade(1)"]']], fades
        m.bangs.clear()
        g.IdleFade(1)
        alphas = []
        for step in range(1, 10):
            alphas += [b[1] for b in m.bangs if b[0] == '!SetTransparency']
            nxt = [b[0] for b in m.bangs if 'IdleFade' in b[0]]
            m.bangs.clear()
            if not nxt:
                break
            assert nxt == ['[!Delay 40][!CommandMeasure MeasureScript "IdleFade(1, %d)"]' % step], nxt
            g.IdleFade(1, step)
        assert alphas[-1] == 153 and len(alphas) == 6 and alphas == sorted(alphas, reverse=True), alphas
        # Back over the skin: opaque at once; a late step of the old fade does nothing
        g.IdleHover(1)
        assert ['!SetTransparency', 255] in m.bangs
        m.bangs.clear()
        g.IdleFade(1, 3)
        assert not m.bangs
        # Leaving with a card open: it waits for the card
        g.CreateNew()
        g.IdleHover(0)
        m.bangs.clear()
        g.IdleFade(3)
        assert not [b for b in m.bangs if b[0] == '!SetTransparency']
        assert m.bangs == [['[!Delay 1000][!CommandMeasure MeasureScript "IdleFade(3)"]']], m.bangs
        g.CardClose()
        m.bangs.clear()
        g.IdleFade(3)
        assert [b for b in m.bangs if b[0] == '!SetTransparency']
        sk.check_clean()
    finally:
        sk.close()
    # IdleOpacity=100: never fades
    sk = Skin(IdleOpacity='100')
    try:
        sk.start(2027, 3, 3, 12)
        sk.g.IdleHover(0)
        sk.g.IdleHover(1)
        assert not [b for b in sk.mock.bangs if 'IdleFade' in b[0] or b[0] == '!SetTransparency']
    finally:
        sk.close()


def test_hide_empty_hours():
    sk = Skin(HideEmptyHours='1', View='day', WORKAREAX='0', WORKAREAY='0', WORKAREAWIDTH='1536',
              WORKAREAHEIGHT='1040', CURRENTCONFIGX='0', CURRENTCONFIGY='0')
    try:
        m, g = sk.mock, sk.g
        os.makedirs(os.path.join(sk.dir, '@Resources', 'ZOrder'))
        sk.start(2027, 3, 5, 9)  # Friday 9:00: events 10:00-11:00 and 14:00-15:00
        H = int(m.vars['Height'])  # 800: hours 8-20, 54 px each under the toolbar and the days
        hours = sorted(hour_y(sk))
        # 9 (now) to 15, the 6 hours of the smallest skin (440): 124 + 6 * 54 + 28
        assert hours[0] == '09:00' and hours[-1] == '15:00', hours
        assert m.opt('BG', 'Shape').startswith('Rectangle 0,0,1400,476,'), m.opt('BG', 'Shape')
        assert (m.opt('SzGrip', 'X'), m.opt('SzGrip', 'Y')) == ('1384', '460')
        assert int(m.opt('CrZone0', 'Y')) + int(m.opt('CrZone0', 'H')) == 448
        # (the window's size counts hidden meters by their place: none is left below)
        sk.g.ShiftView(1); sk.g.ShiftView(-1)
        low = [(k, v) for (k, o), v in m.options.items() if o == 'Y' and int(v) > 476 and not m.shown(k)]
        assert low == [], low
        # Kept inside the work area by its shown height
        m.vars['CURRENTCONFIGY'] = str(1040 - 476 + 10)
        m.bangs.clear()
        g.KeepInWorkArea()
        assert ['!Move', 0, 1040 - 476] in m.bangs
        m.vars['CURRENTCONFIGY'] = '0'
        # Scrolling shows all the hours, from the shown first one; Today goes back
        g.ScrollHours(1)
        assert sorted(hour_y(sk))[0] == '10:00' and m.opt('BG', 'Shape').startswith('Rectangle 0,0,1400,%d,' % H)
        g.GoToday()
        assert sorted(hour_y(sk))[-1] == '15:00'
        # Resizing: the outline starts at the shown height, the new size gives the hours that height
        g.ResizeStart(16, 16)
        assert 'Rectangle 1,1,1398,474,' in m.opt('SzPrev', 'Shape'), m.opt('SzPrev', 'Shape')
        g.ResizeEnd(1400, 476 + 54)
        assert ['!WriteKeyValue', 'Variables', 'Height', 908,
                os.path.join(sk.dir, '@Resources') + os.sep + 'Private.inc'] in m.bangs
        assert m.opt('BG', 'Shape').startswith('Rectangle 0,0,1400,530,'), m.opt('BG', 'Shape')
        # A day without events: all the hours, as without the setting
        sk.at(2027, 3, 7, 9)
        g.ShiftView(2)
        assert len(hour_y(sk)) == 13 and m.opt('BG', 'Shape').startswith('Rectangle 0,0,1400,908,')
        # The week: 6:00 to 23:00 needs more hours than 12: all of them
        g.SetView('week')
        assert len(hour_y(sk)) == 13
        sk.check_clean()
    finally:
        sk.close()


def test_merge_task_times_with_two_same_title_tasks_on_same_day():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        add_event(sk, 3, 'BEGIN:VEVENT\nUID:st1@tasks.google.com\nDTSTART;VALUE=DATE:20270304\n'
                         'SUMMARY:Studio\nX-WC-TASK:NEEDS-ACTION\nX-WC-TASKLIST:L1\nX-WC-TASKID:st1\nEND:VEVENT\n'
                         'BEGIN:VEVENT\nUID:st2@tasks.google.com\nDTSTART;VALUE=DATE:20270304\n'
                         'SUMMARY:Studio\nX-WC-TASK:NEEDS-ACTION\nX-WC-TASKLIST:L1\nX-WC-TASKID:st2\nEND:VEVENT\n')
        add_event(sk, 1, 'BEGIN:VEVENT\nUID:g_st1@google.com\nDTSTART:20270304T090000Z\nDTEND:20270304T100000Z\n'
                         'SUMMARY:Studio\nTRANSP:TRANSPARENT\nEND:VEVENT\n'
                         'BEGIN:VEVENT\nUID:g_st2@google.com\nDTSTART:20270304T140000Z\nDTEND:20270304T150000Z\n'
                         'SUMMARY:Studio\nTRANSP:TRANSPARENT\nEND:VEVENT\n')
        g.Reload(3)
        g.Reload(1)
        assert not any('Studio' in k for k in sk.all_day()), sk.all_day()
        assert not event_meters(sk, 'Studio')
        meters = [i for i in range(1, 81) if m.shown('EvT%d' % i) and m.opt('EvT%d' % i, 'Text').startswith('○ Studio')]
        assert len(meters) == 2, meters
        h1, h2 = int(clock_of(utc(2027, 3, 4, 9))[:2]), int(clock_of(utc(2027, 3, 4, 14))[:2])
        tips = [sk.tip('EvBg%d' % i) for i in meters]
        assert any('%02d:00 – %02d:00' % (h1, h1 + 1) in t for t in tips), tips
        assert any('%02d:00 – %02d:00' % (h2, h2 + 1) in t for t in tips), tips
        sk.check_clean()
    finally:
        sk.close()


def test_merge_task_times_ignores_extra_spaces_in_title():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        add_event(sk, 3, 'BEGIN:VEVENT\nUID:ea1@tasks.google.com\nDTSTART;VALUE=DATE:20270304\n'
                         'SUMMARY:Esame  Analisi \nX-WC-TASK:NEEDS-ACTION\nX-WC-TASKLIST:L1\nX-WC-TASKID:ea1\nEND:VEVENT\n')
        add_event(sk, 1, 'BEGIN:VEVENT\nUID:g_ea1@google.com\nDTSTART:20270304T150000Z\nDTEND:20270304T160000Z\n'
                         'SUMMARY:Esame Analisi\nTRANSP:TRANSPARENT\nEND:VEVENT\n')
        g.Reload(3)
        g.Reload(1)
        assert not any('Analisi' in k for k in sk.all_day()), sk.all_day()
        assert not event_meters(sk, 'Esame')
        assert list(event_meters(sk, '○ Esame')) == [3]
        sk.check_clean()
    finally:
        sk.close()


def test_timed_task_keeps_its_time_across_two_consecutive_renames():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(GHOST_ICS)
        g.Reload(1)
        h0 = int(clock_of(utc(2027, 3, 3, 14))[:2])
        open_card(sk, 'EvBg%d' % event_meters(sk, '○ Simulazione')[2])
        g.ItemEdit()
        m.vars['CreateTitle'] = 'Prova 1'
        g.CreateSubmit()
        i = event_meters(sk, '○ Prova 1')[2]
        assert '%02d:00 – %02d:00' % (h0, h0 + 1) in m.opt('EvT%d' % i, 'Text') + m.opt('EvD%d' % i, 'Text')
        open_card(sk, 'EvBg%d' % i)
        g.ItemEdit()
        m.vars['CreateTitle'] = 'Prova 2'
        g.CreateSubmit()
        assert not any('Prova' in k for k in sk.all_day()) and not event_meters(sk, 'Simulazione')
        i = event_meters(sk, '○ Prova 2')[2]
        assert '%02d:00 – %02d:00' % (h0, h0 + 1) in m.opt('EvT%d' % i, 'Text') + m.opt('EvD%d' % i, 'Text')
        sk.check_clean()
    finally:
        sk.close()


def test_drag_bottom_edge_resizes_event_duration():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        i = event_meter(sk, 'Lezione')
        h = int(m.opt('EvBg%d' % i, 'H'))
        y0 = int(m.opt('EvBg%d' % i, 'Y'))
        s0 = clock_of(utc(2027, 3, 3, 10))
        h0 = int(s0[:2])
        g.DragEvent(i, h - 2, 20)
        assert sk.lua.eval('_WC.edit.drag.mode') == 'resize'
        press_slot = int(sk.lua.eval('_WC.edit.drag.pressSlot'))
        g.DragSlot(press_slot + 2)
        assert m.shown('DragPrev') and int(m.opt('DragPrev', 'Y')) == y0
        assert int(m.opt('DragPrev', 'H')) > h
        assert m.opt('DragPrevTx', 'Text').startswith('%02d:00 - %02d:30' % (h0, h0 + 1)), m.opt('DragPrevTx', 'Text')
        assert m.opt('TbSync', 'Text') == '%02d:00 - %02d:30' % (h0, h0 + 1)
        g.DragSlotDrop(press_slot + 2)
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL + '?action=moveevent&cal=me%40example.com'
                                       '&uid=abc123%40google.com&start=' + enc(utc_of_local(2027, 3, 3, h0, 0))
                                       + '&end=' + enc(utc_of_local(2027, 3, 3, h0 + 1, 30))), task_params(sk)[-1]
        sk.check_clean()
    finally:
        sk.close()


def test_resize_event_clamps_to_minimum_15_minutes():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        i = event_meter(sk, 'Lezione')
        h = int(m.opt('EvBg%d' % i, 'H'))
        h0 = int(clock_of(utc(2027, 3, 3, 10))[:2])
        g.DragEvent(i, h - 2, 20)
        g.DragSlot(1)
        assert m.opt('DragPrevTx', 'Text').startswith('%02d:00 - %02d:15' % (h0, h0)), m.opt('DragPrevTx', 'Text')
        g.DragSlotDrop(1)
        assert task_params(sk)[-1].endswith('&start=' + enc(utc_of_local(2027, 3, 3, h0, 0))
                                            + '&end=' + enc(utc_of_local(2027, 3, 3, h0, 15))), task_params(sk)[-1]
        sk.check_clean()
    finally:
        sk.close()


def test_resize_event_ignores_horizontal_column_change():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        i = event_meter(sk, 'Lezione')
        h = int(m.opt('EvBg%d' % i, 'H'))
        h0 = int(clock_of(utc(2027, 3, 3, 10))[:2])
        g.DragEvent(i, h - 2, 20)
        press_slot = int(sk.lua.eval('_WC.edit.drag.pressSlot'))
        g.DragOver(4)
        assert int(sk.lua.eval('_WC.edit.drag.slotCol')) == 2
        g.DragSlot(press_slot + 1, 20, 10)
        g.DragSlotDrop(press_slot + 1, 20, 10)
        assert list(event_meters(sk, 'Lezione')) == [2]
        assert task_params(sk)[-1].endswith('&start=' + enc(utc_of_local(2027, 3, 3, h0, 0))
                                            + '&end=' + enc(utc_of_local(2027, 3, 3, h0 + 1, 15))), task_params(sk)[-1]
        sk.check_clean()
    finally:
        sk.close()


def test_click_on_bottom_edge_without_moving_still_opens_card():
    sk = edit_skin(ClickAction='card')
    try:
        m, g = sk.mock, sk.g
        i = event_meter(sk, 'Lezione')
        h = int(m.opt('EvBg%d' % i, 'H'))
        g.DragEvent(i, h - 2, 20)
        press_slot = int(sk.lua.eval('_WC.edit.drag.pressSlot'))
        g.DragSlotDrop(press_slot, 20, 2)
        assert m.shown('CrCard') and card_texts(sk)[0] == 'Lezione'
        assert not task_params(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()


def test_edit_timed_task_preserves_merged_time_when_switched_to_event():
    sk = edit_skin(tasks='tasks_v2.ics')
    try:
        m, g = sk.mock, sk.g
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(GHOST_ICS)
        g.Reload(1)
        h0 = int(clock_of(utc(2027, 3, 3, 14))[:2])
        open_card(sk, 'EvBg%d' % event_meters(sk, '○ Simulazione')[2])
        g.ItemEdit()
        texts = card_texts(sk)
        assert 'Its time can only be changed in Google Tasks' in texts, texts
        assert 'Event' in texts and 'Task' in texts
        g.EditType('event')
        texts = card_texts(sk)
        assert 'Its time can only be changed in Google Tasks' not in texts, texts
        assert '%02d:00' % h0 in texts and '%02d:00' % (h0 + 1) in texts, texts
        assert 'capitolo 4 esercizi' in texts, texts
        assert sk.lua.eval('_WC.edit.card.desc') == 'capitolo 4\nesercizi'
        sk.check_clean()
    finally:
        sk.close()


def test_convert_task_to_event_creates_event_then_deletes_task():
    sk = edit_skin(tasks='tasks_v2.ics')
    try:
        m, g = sk.mock, sk.g
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(GHOST_ICS)
        g.Reload(1)
        h0 = int(clock_of(utc(2027, 3, 3, 14))[:2])
        open_card(sk, 'EvBg%d' % event_meters(sk, '○ Simulazione')[2])
        g.ItemEdit()
        g.EditType('event')
        g.ItemSave()
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL + '?action=createevent&cal='
                                       '&title=Simulazione%20Tema%20di%20Esame'
                                       '&start=' + enc(utc_of_local(2027, 3, 3, h0, 0))
                                       + '&end=' + enc(utc_of_local(2027, 3, 3, h0 + 1, 0))
                                       + '&desc=capitolo%204%0Aesercizi'), task_params(sk)[-1]
        assert not event_meters(sk, '○ Simulazione') and list(event_meters(sk, 'Simulazione')) == [2]
        answer(sk, 'OK new-uid@google.com')
        assert task_params(sk)[-1] == '-s -f -L -m 30 ' + SCRIPT_URL + '?action=deletetask&list=L1&task=t-open'
        answer(sk, 'OK')
        assert not event_meters(sk, '○ Simulazione') and list(event_meters(sk, 'Simulazione')) == [2]
        sk.check_clean()
    finally:
        sk.close()


def test_convert_task_to_event_rolls_back_on_error():
    sk = edit_skin(tasks='tasks_v2.ics')
    try:
        m, g = sk.mock, sk.g
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(GHOST_ICS)
        g.Reload(1)
        open_card(sk, 'EvBg%d' % event_meters(sk, '○ Simulazione')[2])
        g.ItemEdit()
        g.EditType('event')
        n = len(task_params(sk))
        g.ItemSave()
        assert len(task_params(sk)) == n + 1 and 'action=createevent' in task_params(sk)[-1]
        answer(sk, 'ERROR calendar not found')
        assert len(task_params(sk)) == n + 1
        assert list(event_meters(sk, '○ Simulazione')) == [2] and not event_meters(sk, 'Simulazione')
        sk.check_clean()
    finally:
        sk.close()


def test_convert_event_to_task_creates_task_then_deletes_event():
    sk = edit_skin(tasks='tasks_v2.ics')
    try:
        m, g = sk.mock, sk.g
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Mia riunione'))
        g.ItemEdit()
        assert 'Event' in card_texts(sk) and 'Task' in card_texts(sk)
        g.EditType('task')
        g.ItemSave()
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL
                                       + '?action=createtask&list=%40default&title=Mia%20riunione&due=2027-03-05')
        assert not event_meters(sk, 'Mia riunione') and chip_col(sk, sk.all_day()['○ Mia riunione']) == 4
        answer(sk, 'OK t-conv')
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL
                                       + '?action=deleteevent&cal=me%40example.com&uid=mine%40google.com&scope=one')
        answer(sk, 'OK')
        assert not event_meters(sk, 'Mia riunione') and chip_col(sk, sk.all_day()['○ Mia riunione']) == 4
        sk.check_clean()
    finally:
        sk.close()


def test_recurring_event_does_not_offer_task_conversion():
    sk = edit_skin(tasks='tasks_v2.ics')
    try:
        m, g = sk.mock, sk.g
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[2])
        g.ItemEdit()
        assert 'Task' not in card_texts(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()


def test_task_list_labels_short_full_hide_and_disambiguation():
    # ShowTaskList=short (default in Settings.inc), full and hide
    assert read_vars(SETTINGS_FILE)['ShowTaskList'] == 'short'
    ics = ('BEGIN:VCALENDAR\r\nVERSION:2.0\r\nX-WR-CALNAME:Google Tasks\r\nX-WC-VERSION:3\r\n'
           'X-WC-LIST;ID=L1;DEFAULT=1:Le mie attività\r\n'
           'X-WC-LIST;ID=L2:Analisi Matematica 1 - 1° Parziale\r\n'
           'X-WC-LIST;ID=L3:Analisi Matematica 1 - 2° Parziale\r\n'
           'X-WC-LIST;ID=L4:Geometria ed Algebra Lineare\r\n'
           'X-WC-LIST;ID=L5:Sport\r\n'
           'X-WC-LIST;ID=L6:Strategie (attuali) di vita\r\n'
           'X-WC-LIST;ID=L7:Storia Contemporanea\r\n'
           'X-WC-LIST;ID=L8:Scienza Costruzioni\r\n'
           'BEGIN:VEVENT\r\nUID:t1@tasks.google.com\r\nDTSTART;VALUE=DATE:20270303\r\n'
           'SUMMARY:Studiare Lezione 15\r\nCATEGORIES:Analisi Matematica 1 - 2° Parziale\r\n'
           'X-WC-TASK:NEEDS-ACTION\r\nX-WC-TASKLIST:L3\r\nX-WC-TASKID:t1\r\nEND:VEVENT\r\n'
           'BEGIN:VEVENT\r\nUID:t2@tasks.google.com\r\nDTSTART;VALUE=DATE:20270303\r\n'
           'SUMMARY:Studiare Lezione 15\r\nCATEGORIES:Geometria ed Algebra Lineare\r\n'
           'X-WC-TASK:NEEDS-ACTION\r\nX-WC-TASKLIST:L4\r\nX-WC-TASKID:t2\r\nEND:VEVENT\r\n'
           'BEGIN:VEVENT\r\nUID:t3@tasks.google.com\r\nDTSTART;VALUE=DATE:20270303\r\n'
           'SUMMARY:Trovare penna\r\nCATEGORIES:Le mie attività\r\n'
           'X-WC-TASK:NEEDS-ACTION\r\nX-WC-TASKLIST:L1\r\nX-WC-TASKID:t3\r\nEND:VEVENT\r\n'
           'BEGIN:VEVENT\r\nUID:t4@tasks.google.com\r\nDTSTART;VALUE=DATE:20270303\r\n'
           'SUMMARY:Corsa\r\nCATEGORIES:Sport\r\n'
           'X-WC-TASK:NEEDS-ACTION\r\nX-WC-TASKLIST:L5\r\nX-WC-TASKID:t4\r\nEND:VEVENT\r\n'
           'BEGIN:VEVENT\r\nUID:t5@tasks.google.com\r\nDTSTART;VALUE=DATE:20270303\r\n'
           'SUMMARY:Piano\r\nCATEGORIES:Strategie (attuali) di vita\r\n'
           'X-WC-TASK:NEEDS-ACTION\r\nX-WC-TASKLIST:L6\r\nX-WC-TASKID:t5\r\nEND:VEVENT\r\n'
           'BEGIN:VEVENT\r\nUID:t6@tasks.google.com\r\nDTSTART;VALUE=DATE:20270304\r\n'
           'SUMMARY:Cap 1\r\nCATEGORIES:Storia Contemporanea\r\n'
           'X-WC-TASK:NEEDS-ACTION\r\nX-WC-TASKLIST:L7\r\nX-WC-TASKID:t6\r\nEND:VEVENT\r\n'
           'BEGIN:VEVENT\r\nUID:t7@tasks.google.com\r\nDTSTART;VALUE=DATE:20270304\r\n'
           'SUMMARY:Cap 1\r\nCATEGORIES:Scienza Costruzioni\r\n'
           'X-WC-TASK:NEEDS-ACTION\r\nX-WC-TASKLIST:L8\r\nX-WC-TASKID:t7\r\nEND:VEVENT\r\n'
           'END:VCALENDAR\r\n')
    sk = edit_skin(ShowTaskList='short', AllDayRows=8)
    try:
        m, g = sk.mock, sk.g
        set_feed(sk, 3, ics)
        ad = sk.all_day()
        # The two "Studiare Lezione 15" tasks are clearly distinguished by their list code
        assert '○ AM1-2P · Studiare Lezione 15' in ad, ad
        assert '○ GAL · Studiare Lezione 15' in ad, ad
        # Default list ("Le mie attività") has no prefix; short list ("Sport") stays as-is
        assert '○ Trovare penna' in ad, ad
        assert '○ Sport · Corsa' in ad, ad
        assert '○ SV · Piano' in ad, ad
        # Two lists whose initials would collide ("SC") are deterministically disambiguated
        assert '○ StCo · Cap 1' in ad and '○ ScCo · Cap 1' in ad, ad
        # Tooltip keeps the clean title on the first line and the full list on the Task line
        tip = sk.tip('ADBg%d' % ad['○ GAL · Studiare Lezione 15'])
        assert tip.startswith('○ Studiare Lezione 15#CRLF#Task · Geometria ed Algebra Lineare'), tip
        # Moving a task to another list updates its chip tag immediately
        open_card(sk, 'ADBg%d' % ad['○ GAL · Studiare Lezione 15'])
        g.ItemEdit()
        g.CardCycle('list', -2)  # Analisi Matematica 1 - 1° Parziale (L2)
        press(sk)
        g.ItemSave()
        assert '○ AM1-1P · Studiare Lezione 15' in sk.all_day(), sk.all_day()
        answer(sk, 'OK t2-moved')
        # Month view and minimized tile also show the tag
        g.SetView('month')
        ml = [text for _, text, _ in month_lines(sk)]
        assert any(t.startswith('○ AM1-2P · Studiare') for t in ml), ml
        assert any(t.startswith('○ AM1-1P · Studiare') for t in ml), ml
        g.SetView('week')
        g.Minimize()
        mini_texts = [m.opt('MiniTl%d' % k, 'Text') for k in range(1, 6) if m.shown('MiniTl%d' % k)]
        assert any('AM1-2P · Studiare Lezione 15' in t for t in mini_texts), mini_texts
        g.MiniRestore()
        sk.check_clean()
    finally:
        sk.close()
    # ShowTaskList=full shows the full list name
    sk = edit_skin(ShowTaskList='full', View='day', AllDayRows=8)
    try:
        set_feed(sk, 3, ics)
        ad = sk.all_day()
        assert any(k.startswith('○ Analisi Matematica 1 - 2° Parziale · Studiare Lezione 15') for k in ad), ad
        assert any(k.startswith('○ Geometria ed Algebra Lineare · Studiare Lezione 15') for k in ad), ad
        assert '○ Trovare penna' in ad, ad
        sk.check_clean()
    finally:
        sk.close()


def test_tb_title_opens_find_card_and_keeps_skin_draggable():
    ini = open(INI_FILE, encoding='utf-8-sig').read()
    for meter in ('TbTitle', 'TbWeekBg', 'TbWeek'):
        sec = ini.split('[%s]' % meter)[1].split('\n\n')[0]
        assert 'FindOpen()' in sec, (meter, sec)
        assert 'LeftMouseDownAction=' not in sec and 'StyItem' not in sec, (meter, sec)
    assert 'FindOpen()' in ini.split('[BtnSearch]')[1].split('\n\n')[0]
    assert 'FindOpen()' in ini.split('ContextAction3=')[1].split('\n')[0]
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        os.makedirs(os.path.join(sk.dir, '@Resources', 'ZOrder'), exist_ok=True)
        assert m.shown('BtnSearch') and int(m.opt('BtnSearch', 'X')) == 1400 - 132
        assert sk.tip('BtnSearch') == 'Search'
        assert sk.tip('TbTitle') == 'Click: search events/tasks or go to a date'
        assert sk.tip('TbWeekBg') == 'Click: search events/tasks or go to a date'
        run_action(sk, ini.split('[BtnSearch]')[1].split('\n\n')[0])
        assert m.shown('CrCard') and m.shown('CrDismiss')
        assert ['!CommandMeasure', 'MeasureCreateInput', 'ExecuteBatch 1'] in m.bangs
        find_path = os.path.join(sk.dir, '@Resources', 'ZOrder', 'Find.txt')
        assert os.path.isfile(find_path)
        # Clicking search button again toggles it closed
        run_action(sk, ini.split('[BtnSearch]')[1].split('\n\n')[0])
        assert not m.shown('CrCard') and not os.path.isfile(find_path)
        sk.check_clean()
    finally:
        sk.close()

    # Test Italian tip and btn=0 position
    sk = edit_skin(Language='it', ShowMinimizeButton='0')
    try:
        m, g = sk.mock, sk.g
        assert m.shown('BtnSearch') and int(m.opt('BtnSearch', 'X')) == 1400 - 92
        assert sk.tip('BtnSearch') == 'Cerca'
        sk.check_clean()
    finally:
        sk.close()


def test_find_card_initial_state_shows_quick_jumps_and_upcoming():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        g.FindOpen()
        tx = card_texts(sk)
        assert 'Today' in tx and 'Next week' in tx and 'Next month' in tx, tx
        assert 'Upcoming' in tx, tx
        # Upcoming events and open tasks from sample.ics + tasks_v2.ics
        assert any('Dentist' in t or 'Call Mom' in t or 'Team Standup' in t or 'Meeting' in t or 'Task' in t or 'Daily' in t for t in tx), tx
        for (meter, opt), val in m.options.items():
            if opt in ('X', 'Y', 'W', 'H'):
                assert re.match(r'^-?\d+$', str(val)), (meter, opt, val)
        # Clicking "Next week" chip jumps 7 days ahead and closes the card
        g.FindGo(g._WC.daysFromCivil(2027, 3, 10))
        assert not m.shown('CrCard')
        assert m.opt('DayNum2', 'Text') == '10'
        sk.check_clean()
    finally:
        sk.close()


def test_find_card_jumps_to_date_on_enter():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        g.FindOpen()
        n = g._WC.edit.box.n
        m.vars['CreateTitle'] = '15/12/2026'
        g.CreateSubmit(n)
        assert not m.shown('CrCard')
        assert m.opt('TbTitle', 'Text') == 'December 2026'
        assert m.opt('DayNum1', 'Text') == '15'
        sk.check_clean()
    finally:
        sk.close()


def test_find_card_parses_month_name_alone():
    sk = edit_skin(Language='it')
    try:
        m, g = sk.mock, sk.g
        os.makedirs(os.path.join(sk.dir, '@Resources', 'ZOrder'), exist_ok=True)
        today = g._WC.daysFromCivil(2026, 11, 9)
        d1, k1 = g._WC.edit.parseDate('marzo 2027', today, today)
        assert (d1, k1) == (g._WC.daysFromCivil(2027, 3, 1), 'month')
        d2, k2 = g._WC.edit.parseDate('march 2027', today, today)
        assert (d2, k2) == (g._WC.daysFromCivil(2027, 3, 1), 'month')
        d3, k3 = g._WC.edit.parseDate('marzo', today, today)
        assert (d3, k3) == (g._WC.daysFromCivil(2027, 3, 1), 'month')
        d4, k4 = g._WC.edit.parseDate('dicembre', today, today)
        assert (d4, k4) == (g._WC.daysFromCivil(2026, 12, 1), 'month')

        g.FindOpen()
        n = g._WC.edit.box.n
        typed_path = os.path.join(sk.dir, '@Resources', 'ZOrder', 'Typed.txt')
        open(typed_path, 'wb').write(b'WC\nmarzo 2027')
        g.FindLive(n)
        tx = card_texts(sk)
        assert any('Vai a Marzo 2027' in t for t in tx), tx
        m.vars['CreateTitle'] = 'marzo 2027'
        g.CreateSubmit(n)
        assert not m.shown('CrCard')
        assert m.opt('TbTitle', 'Text') == 'Feb \u2013 Mar 2027' or 'Marzo 2027' in m.opt('TbTitle', 'Text')
        sk.check_clean()
    finally:
        sk.close()


def test_find_card_live_search_matches_events_and_tasks_and_opens_detail():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        os.makedirs(os.path.join(sk.dir, '@Resources', 'ZOrder'), exist_ok=True)
        ics = ('BEGIN:VCALENDAR\r\nVERSION:2.0\r\n'
               'BEGIN:VEVENT\r\nUID:exam1@google.com\r\nDTSTART:20270615T090000Z\r\nDTEND:20270615T110000Z\r\n'
               'SUMMARY:Esame Universit\u00e0 Geometria\r\nLOCATION:Aula Magna\r\nDESCRIPTION:Portare calcolatrice\r\n'
               'END:VEVENT\r\nEND:VCALENDAR\r\n')
        set_feed(sk, 1, ics)
        g.FindOpen()
        n = g._WC.edit.box.n
        typed_path = os.path.join(sk.dir, '@Resources', 'ZOrder', 'Typed.txt')

        # Accent-insensitive live search on event title
        open(typed_path, 'wb').write(b'WC\nuniversita')
        g.FindLive(n)
        tx = card_texts(sk)
        assert any('Esame Universit' in t and 'Aula Magna' in t for t in tx), tx
        assert '\u00d7' in tx, tx

        # Search by location
        open(typed_path, 'wb').write(b'WC\nmagna')
        g.FindLive(n)
        assert any('Esame Universit' in t for t in card_texts(sk))

        # Search by description snippet
        open(typed_path, 'wb').write(b'WC\ncalcolatrice')
        g.FindLive(n)
        assert any('Portare calcolatrice' in t for t in card_texts(sk))

        # Search for a task title from tasks_v2.ics
        open(typed_path, 'wb').write(b'WC\nsimulazione')
        g.FindLive(n)
        assert any('Simulazione' in t for t in card_texts(sk)), card_texts(sk)

        # Up/Down step selection and pick
        open(typed_path, 'wb').write(b'WC\nuniversita')
        g.FindLive(n)
        g.FindStep(n, 1)
        g.FindPick(1)
        assert m.shown('CrCard')
        assert g._WC.edit.card.mode == 'detail'
        assert 'Esame Universit' in g._WC.edit.card.it.title
        assert m.opt('TbTitle', 'Text') == 'June 2027'
        sk.check_clean()
    finally:
        sk.close()


def test_find_card_deduplicates_recurring_events():
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        os.makedirs(os.path.join(sk.dir, '@Resources', 'ZOrder'), exist_ok=True)
        ics = ('BEGIN:VCALENDAR\r\nVERSION:2.0\r\n'
               'BEGIN:VEVENT\r\nUID:weekly-lec@google.com\r\nDTSTART:20270301T100000Z\r\nDTEND:20270301T120000Z\r\n'
               'RRULE:FREQ=WEEKLY\r\nSUMMARY:Weekly Lecture\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n')
        set_feed(sk, 1, ics)
        g.FindOpen()
        n = g._WC.edit.box.n
        typed_path = os.path.join(sk.dir, '@Resources', 'ZOrder', 'Typed.txt')
        open(typed_path, 'wb').write(b'WC\nWeekly Lecture')
        g.FindLive(n)
        rows = [r for r in g._WC.edit.card.rows.values() if r.kind == 'item' and r.it.title == 'Weekly Lecture']
        assert len(rows) == 1, len(rows)
        # First upcoming occurrence on or after 2027-03-03 is Monday 2027-03-08
        assert rows[0].day == g._WC.daysFromCivil(2027, 3, 8)
        sk.check_clean()
    finally:
        sk.close()


def test_countdown_pill_from_detail_card_and_find_card_and_settings():
    sk = edit_skin(Language='it')
    try:
        m, g = sk.mock, sk.g
        os.makedirs(os.path.join(sk.dir, '@Resources', 'ZOrder'), exist_ok=True)
        ics = ('BEGIN:VCALENDAR\r\nVERSION:2.0\r\n'
               'BEGIN:VEVENT\r\nUID:exam-cd@google.com\r\nDTSTART:20270317T090000Z\r\nDTEND:20270317T110000Z\r\n'
               'SUMMARY:Esame Analisi 1\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n')
        set_feed(sk, 1, ics)
        assert not m.shown('TbCountdownBg') and not m.shown('TbCountdown')

        # 1. Open Search card, find "Esame Analisi 1", open its detail card, and click "Conto alla rovescia"
        g.FindOpen()
        n = g._WC.edit.box.n
        typed_path = os.path.join(sk.dir, '@Resources', 'ZOrder', 'Typed.txt')
        open(typed_path, 'wb').write(b'WC\nEsame Analisi')
        g.FindLive(n)
        g.FindPick(1)
        assert m.shown('CrCard') and g._WC.edit.card.mode == 'detail'
        tx = card_texts(sk)
        assert 'Conto alla rovescia' in tx, tx

        # Pin as countdown from detail card
        g.ItemCountdown()
        assert not m.shown('CrCard')
        assert m.shown('TbCountdownBg') and m.shown('TbCountdown')
        # Today in edit_skin is 2027-03-03; 2027-03-17 is 14 days away
        assert m.opt('TbCountdown', 'Text') == 'Esame Analisi 1 \u00b7 -14g', m.opt('TbCountdown', 'Text')
        tip = sk.tip('TbCountdownBg')
        assert 'Esame Analisi 1' in tip and 'mancano 14 giorni' in tip, tip
        assert ['!WriteKeyValue', 'Variables', 'CountdownDate', '2027-03-17',
                os.path.join(sk.dir, '@Resources', 'Private.inc')] in m.bangs

        # 2. Navigate back to today, then click the countdown pill to jump to 2027-03-17
        g.GoToday()
        assert m.opt('DayNum2', 'Text') == '3'
        g.CountdownGo()
        assert m.opt('DayNum2', 'Text') == '17'

        # 3. Reopen the event's detail card: button now says "Rimuovi conto"
        ev_idx = [i for i in range(1, 81) if m.shown('EvT%d' % i) and 'Esame Analisi 1' in m.opt('EvT%d' % i, 'Text')][0]
        g.ItemCard('ev', ev_idx)
        assert 'Rimuovi conto' in card_texts(sk), card_texts(sk)
        g.CountdownClear()
        assert not m.shown('TbCountdownBg') and not m.shown('TbCountdown')
        g.CardClose()

        # 4. Pin a date directly from the Search / Go to date card ("20/03/2027")
        g.GoToday()
        g.CardBoxes(n)
        g.FindOpen()
        n = g._WC.edit.box.n
        open(typed_path, 'wb').write(b'WC\n20/03/2027')
        g.FindLive(n)
        tx = card_texts(sk)
        assert any('tra 17 giorni' in t for t in tx), tx
        assert 'Conto alla rovescia' in tx, tx
        g.CountdownFromFind(1)
        assert not m.shown('CrCard')
        assert m.shown('TbCountdown') and m.opt('TbCountdown', 'Text') == '-17g (20 mar)', m.opt('TbCountdown', 'Text')

        # 5. Minimized tile also shows the active countdown
        g.Minimize()
        assert '-17g (20 mar)' in m.opt('MiniMonth', 'Text'), m.opt('MiniMonth', 'Text')
        g.MiniRestore()
        sk.check_clean()
    finally:
        sk.close()

    # 6. Countdown configured via CountdownDate / CountdownTitle in Settings.inc (urgent <= 3 days)
    sk = edit_skin(CountdownDate='2027-03-05', CountdownTitle='Fisica 1')
    try:
        m, g = sk.mock, sk.g
        assert m.shown('TbCountdown') and m.opt('TbCountdown', 'Text') == 'Fisica 1 \u00b7 -2d', m.opt('TbCountdown', 'Text')
        # Urgent (<= 3 days) uses high-priority color
        assert '217,48,37,255' in m.opt('TbCountdownBg', 'Shape'), m.opt('TbCountdownBg', 'Shape')
        sk.check_clean()
    finally:
        sk.close()

    # 7. Countdown stays visible across all months and views at narrower widths (e.g. 1121 px, 900 px)
    sk = edit_skin(Width=1121, Height=764, View='month',
                   CountdownDate='2027-06-15', CountdownTitle='Esame di Analisi Matematica 1')
    try:
        m, g = sk.mock, sk.g
        # Trailing space before ellipsis is stripped cleanly
        assert m.shown('TbCountdown') and m.opt('TbCountdown', 'Text') == 'Esame di Analisi\u2026 \u00b7 -104d', m.opt('TbCountdown', 'Text')
        # Step through all 12 months (including long names like September/November/December)
        for _ in range(12):
            g.ShiftView(1)
            assert m.shown('TbCountdown') and m.shown('TbCountdownBg'), m.opt('TbTitle', 'Text')
        # Switch through all views (week, 3day, day, month) — countdown pill always stays visible
        for v in ('week', '3day', 'day', 'month'):
            g.SetView(v)
            assert m.shown('TbCountdown') and m.shown('TbCountdownBg'), v
        # Even at narrow width (900 px) in week view, countdown stays visible by shortening gracefully
        g.SetView('week')
        g._WC.edit.applySize(900, 764)
        assert m.shown('TbCountdown') and '-104d' in m.opt('TbCountdown', 'Text'), m.opt('TbCountdown', 'Text')
        sk.check_clean()
    finally:
        sk.close()


def test_event_with_custom_color_draws_in_that_color():
    # Feed 1 has default color Peacock (3,155,229,255), past faded to 180,225,247,255.
    # Events with COLOR:11 (Tomato: 213,0,0,255), COLOR:crimson (220,20,60,255),
    # COLOR:#0B8043 (Basil '10': 11,128,67,255), or X-WC-ECOLOR;UID=...:5 (Banana: 246,191,38,255)
    # draw in their own custom color across week view, month view, minimized tile, detail card,
    # find card, and drag previews, including past-faded versions.
    ics_cal = (
        'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nX-WR-CALNAME:me@example.com\r\n'
        'BEGIN:VEVENT\r\nUID:tom-ev@google.com\r\nDTSTART:20270303T140000Z\r\nDTEND:20270303T150000Z\r\n'
        'SUMMARY:Urgent meeting\r\nCOLOR:11\r\nEND:VEVENT\r\n'
        'BEGIN:VEVENT\r\nUID:past-ev@google.com\r\nDTSTART:20270302T090000Z\r\nDTEND:20270302T100000Z\r\n'
        'SUMMARY:Past banana\r\nEND:VEVENT\r\n'
        'BEGIN:VEVENT\r\nUID:ad-ev@google.com\r\nDTSTART;VALUE=DATE:20270304\r\nDTEND;VALUE=DATE:20270305\r\n'
        'SUMMARY:Conference\r\nX-GOOGLE-COLOR:#0b8043\r\nEND:VEVENT\r\n'
        'BEGIN:VEVENT\r\nUID:css-ev@google.com\r\nDTSTART:20270304T110000Z\r\nDTEND:20270304T120000Z\r\n'
        'SUMMARY:Crimson call\r\nCOLOR:crimson\r\nEND:VEVENT\r\n'
        'BEGIN:VEVENT\r\nUID:norm-ev@google.com\r\nDTSTART:20270304T150000Z\r\nDTEND:20270304T160000Z\r\n'
        'SUMMARY:Normal event\r\nEND:VEVENT\r\n'
        'END:VCALENDAR\r\n'
    )
    ics_tasks = (
        'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nX-WR-CALNAME:Google Tasks\r\nX-WC-VERSION:4\r\n'
        'X-WC-ECOLOR;UID=past-ev@google.com:5\r\n'
        'END:VCALENDAR\r\n'
    )
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        set_feed(sk, 1, ics_cal)
        set_feed(sk, 3, ics_tasks)

        def ev_shape_for(title_sub):
            for idx in range(1, 20):
                if m.shown('EvT%d' % idx) and title_sub in (m.opt('EvT%d' % idx, 'Text') or ''):
                    return idx, m.opt('EvBg%d' % idx, 'Shape')
            raise AssertionError('Timed event not found: ' + title_sub)

        def ad_shape_for(title_sub):
            for idx in range(1, 20):
                if m.shown('ADTx%d' % idx) and title_sub in (m.opt('ADTx%d' % idx, 'Text') or ''):
                    return idx, m.opt('ADBg%d' % idx, 'Shape')
            raise AssertionError('All-day event not found: ' + title_sub)

        # 1. Timed event with COLOR:11 draws in Tomato (213,0,0,255)
        tom_idx, tom_sh = ev_shape_for('Urgent meeting')
        assert 'Fill Color 213,0,0,255' in tom_sh, tom_sh

        # 2. Past timed event with X-WC-ECOLOR:5 (Banana 246,191,38) draws faded with bg (255,255,255, 0.7) -> 252,236,190,255
        _, past_sh = ev_shape_for('Past banana')
        assert 'Fill Color 252,236,190,255' in past_sh, past_sh

        # 3. All-day event with X-GOOGLE-COLOR:#0b8043 (Basil '10') draws in 11,128,67,255
        ad_idx, ad_sh = ad_shape_for('Conference')
        assert 'Fill Color 11,128,67,255' in ad_sh, ad_sh

        # 4. Timed event with CSS3 COLOR:crimson draws in 220,20,60,255
        _, css_sh = ev_shape_for('Crimson call')
        assert 'Fill Color 220,20,60,255' in css_sh, css_sh

        # 5. Normal event without custom color still draws in Feed 1's color (3,155,229,255)
        _, norm_sh = ev_shape_for('Normal event')
        assert 'Fill Color 3,155,229,255' in norm_sh, norm_sh

        def cr_shapes():
            return '\n'.join(m.opt('CrCard', 'Shape' if s == 1 else ('Shape%d' % s)) or '' for s in range(1, 25))

        # 6. Detail card dot uses custom color (213,0,0,255)
        g.ItemCard('ev', tom_idx)
        assert 'Fill Color 213,0,0,255' in cr_shapes(), cr_shapes()
        g.CardClose()

        # 7. Find card dot uses custom color (213,0,0,255 and 11,128,67,255)
        g.FindOpen()
        fsh = cr_shapes()
        assert 'Fill Color 213,0,0,255' in fsh and 'Fill Color 11,128,67,255' in fsh, fsh
        g.CardClose()

        # 8. Dragging timed event previews in its custom color (213,0,0,150)
        g.DragEvent(tom_idx, 10, 20)
        g.DragOver(3)
        g.DragSlot(25)
        assert 'Fill Color 213,0,0,150' in (m.opt('DragPrev', 'Shape') or ''), m.opt('DragPrev', 'Shape')
        g.DragCancel()

        # 9. Dragging all-day event previews in its custom color (11,128,67)
        g.DragStart(ad_idx)
        g.DragOver(4)
        assert 'Fill Color 11,128,67,150' in (m.opt('DragPrev', 'Shape') or ''), m.opt('DragPrev', 'Shape')
        g.DragCancel()

        # 10. Month view draws all-day chip and timed dots in their custom colors
        g.SetView('month')
        mshapes = '\n'.join(
            (m.opt('MShp%d' % i, 'Shape' if s == 1 else ('Shape%d' % s)) or '')
            for i in range(1, 43) if m.shown('MShp%d' % i)
            for s in range(1, 8)
        )
        assert 'Fill Color 213,0,0,255' in mshapes, mshapes
        assert 'Fill Color 11,128,67,255' in mshapes, mshapes
        assert 'Fill Color 220,20,60,255' in mshapes, mshapes
        assert 'Fill Color 252,236,190,255' in mshapes, mshapes
        g.SetView('week')

        # 11. Minimized tile dot uses custom color
        g.Minimize()
        minish = '\n'.join(m.opt('MiniBg', 'Shape' if s == 1 else ('Shape%d' % s)) or '' for s in range(1, 15))
        assert 'Fill Color 213,0,0,255' in minish and 'Fill Color 11,128,67,255' in minish, minish
        g.MiniRestore()
        sk.check_clean()
    finally:
        sk.close()


def test_create_and_edit_event_color_sends_color_param():
    ics_v4 = open(os.path.join(FIXTURES, 'tasks_v3.ics'), encoding='utf-8').read().replace('X-WC-VERSION:3', 'X-WC-VERSION:4')
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        set_feed(sk, 3, ics_v4)
        assert g._WC.edit.scriptV == 4

        # 1. Create event with custom color picked via CardMenu('color') / CardPick
        g.CreateAt(3, 60)
        assert card_el(sk, 'Calendar color' + ARROW) is not None, card_texts(sk)
        # Compact card height fits inside 440px screen height
        assert int(m.opt('CrCard', 'H')) <= 420, m.opt('CrCard', 'H')
        press(sk)
        g.CardMenu('color')
        assert card_el(sk, 'Event color') is not None, card_texts(sk)
        # Pick Tomato (colorId '11', index 12 in menu: 1 is Calendar color, 2..12 are '1'..'11')
        g.CardMenuScroll(5)
        el_tom = card_el(sk, 'Tomato')
        assert el_tom is not None, card_texts(sk)
        run_action(sk, m.opt(el_tom, 'LeftMouseUpAction'))
        assert card_el(sk, 'Tomato' + ARROW) is not None, card_texts(sk)
        # Draft preview on calendar uses Tomato (213,0,0,255)
        assert 'Fill Color 213,0,0,255' in (m.opt('CrDraft', 'Shape') or ''), m.opt('CrDraft', 'Shape')
        press(sk)
        g.CardTitle()
        m.vars['CreateTitle'] = 'Red deadline'
        g.CreateSubmit()
        assert 'action=createevent' in task_params(sk)[-1] and '&color=11' in task_params(sk)[-1], task_params(sk)[-1]
        answer(sk, 'OK red-uid@google.com')
        # Optimistically created event draws in Tomato (213,0,0,255)
        i_red = event_meter(sk, 'Red deadline')
        assert 'Fill Color 213,0,0,255' in (m.opt('EvBg%d' % i_red, 'Shape') or ''), m.opt('EvBg%d' % i_red, 'Shape')

        # 2. Edit an existing event to set a custom color, then reset back to Calendar color ('')
        idx = event_meter(sk, 'Lezione')
        open_card(sk, 'EvBg%d' % idx)
        g.ItemEdit()
        assert card_el(sk, 'Calendar color' + ARROW) is not None, card_texts(sk)
        press(sk)
        # Cycle color with mouse wheel (CardCycle('color', 2) -> Sage '2', 51,182,121,255)
        g.CardCycle('color', 2)
        assert card_el(sk, 'Sage' + ARROW) is not None, card_texts(sk)
        g.ItemSave()
        assert 'action=editevent' in task_params(sk)[-1] and 'uid=abc123%40google.com' in task_params(sk)[-1] and '&color=2' in task_params(sk)[-1], task_params(sk)[-1]
        answer(sk, 'OK')
        idx = event_meter(sk, 'Lezione')
        assert 'Fill Color 51,182,121,255' in (m.opt('EvBg%d' % idx, 'Shape') or ''), m.opt('EvBg%d' % idx, 'Shape')

        # Duplicate preserves the custom color ('2' Sage)
        open_card(sk, 'EvBg%d' % idx)
        g.ItemDuplicate()
        assert card_el(sk, 'Sage' + ARROW) is not None, card_texts(sk)
        press(sk)
        g.CardClose()

        # Reset Lezione back to Calendar color ('')
        open_card(sk, 'EvBg%d' % idx)
        g.ItemEdit()
        assert card_el(sk, 'Sage' + ARROW) is not None, card_texts(sk)
        press(sk)
        g.CardMenu('color')
        el_cal = card_el(sk, 'Calendar color')
        assert el_cal is not None, card_texts(sk)
        run_action(sk, m.opt(el_cal, 'LeftMouseUpAction'))
        g.ItemSave()
        assert task_params(sk)[-1].endswith('&color='), task_params(sk)[-1]
        answer(sk, 'OK')
        idx = event_meter(sk, 'Lezione')
        assert 'Fill Color 3,155,229,255' in (m.opt('EvBg%d' % idx, 'Shape') or ''), m.opt('EvBg%d' % idx, 'Shape')
        sk.check_clean()
    finally:
        sk.close()


def test_gs_create_and_edit_event_color_id():
    import json
    import shutil
    import subprocess
    node = shutil.which('node')
    assert node, 'node is required to run tools/GoogleTasksFeed.gs'
    gs = open(os.path.join(ROOT, 'tools', 'GoogleTasksFeed.gs'), encoding='utf-8').read()
    harness = gs + r"""
var calls = [];
var PropertiesService = { getScriptProperties: function () { return { getProperty: function () { return null; } }; } };
var Utilities = { formatDate: function () { return '20270301T080000Z'; } };
var Tasks = {
  Tasklists: {
    list: function () { return { items: [{ id: 'L1', title: 'My Tasks' }] }; },
    get: function () { return { id: 'L1' }; }
  },
  Tasks: { list: function () { return { items: [] }; } }
};
var Calendar = {
  Calendars: { get: function () { return { timeZone: 'Europe/Rome' }; } },
  Events: {
    insert: function (r, c) { calls.push(['insert', r, c]); return { iCalUID: 'new@google.com' }; },
    list: function (c, a) {
      if (a.iCalUID) return { items: [{ id: 'ev1', iCalUID: a.iCalUID, start: { dateTime: '2027-03-03T09:00:00Z' }, end: { dateTime: '2027-03-03T10:00:00Z' } }] };
      return { items: [
        { id: 'e1', iCalUID: 'col1@google.com', colorId: '11', status: 'confirmed' },
        { id: 'e2_inst', iCalUID: 'rec@google.com', recurringEventId: 'e2', originalStartTime: { dateTime: '2027-03-05T10:00:00.000Z' }, colorId: '2', status: 'confirmed' },
        { id: 'e3', iCalUID: 'noc@google.com', status: 'confirmed' },
        { id: 'e4', iCalUID: 'del@google.com', colorId: '5', status: 'cancelled' }
      ] };
    },
    patch: function (r, c, id) { calls.push(['patch', r, c, id]); }
  }
};
function w(p) { calls = []; return [write(p), calls]; }
console.log(JSON.stringify({
  feed: buildFeed(),
  createCol: w({ action: 'createevent', title: 'Colored', start: '2027-03-03T09:00:00Z', end: '2027-03-03T10:00:00Z', color: '11' }),
  createBad: w({ action: 'createevent', title: 'Colored', start: '2027-03-03T09:00:00Z', end: '2027-03-03T10:00:00Z', color: '12' }),
  editCol: w({ action: 'editevent', uid: 'ev1@google.com', color: '7' }),
  clearCol: w({ action: 'editevent', uid: 'ev1@google.com', color: '' }),
  editBad: w({ action: 'editevent', uid: 'ev1@google.com', color: '0' })
}));
"""
    res = subprocess.run([node, '-'], input=harness, capture_output=True, encoding='utf-8')
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    feed = out['feed']
    assert 'X-WC-VERSION:6\r\n' in feed, feed
    assert 'X-WC-ECOLOR;UID=col1@google.com:11\r\n' in feed, feed
    assert 'X-WC-ECOLOR;UID=rec@google.com;ORIG=2027-03-05T10:00:00Z:2\r\n' in feed, feed
    assert 'noc@google.com' not in feed and 'del@google.com' not in feed, feed
    assert out['createCol'] == ['OK new@google.com', [['insert', {
        'summary': 'Colored', 'start': {'dateTime': '2027-03-03T09:00:00Z'},
        'end': {'dateTime': '2027-03-03T10:00:00Z'}, 'colorId': '11'
    }, 'primary']]], out['createCol']
    assert out['createBad'] == ['ERROR bad color', []], out['createBad']
    assert out['editCol'] == ['OK', [['patch', {'colorId': '7'}, 'primary', 'ev1']]], out['editCol']
    assert out['clearCol'] == ['OK', [['patch', {'colorId': None}, 'primary', 'ev1']]], out['clearCol']
    assert out['editBad'] == ['ERROR bad color', []], out['editBad']


def test_settings_opens_closes_and_toolbar_gear():
    for mini_btn, gear_x in ((1, 1400 - 92), (0, 1400 - 52)):
        sk = Skin(Width=1400, ShowMinimizeButton=mini_btn)
        try:
            sk.start(2027, 3, 3, 12)
            m, g = sk.mock, sk.g
            assert m.shown('BtnSettings') and int(m.opt('BtnSettings', 'X')) == gear_x
            assert sk.tip('BtnSettings') == 'Settings'
            assert m.opt('Rainmeter', 'ContextTitle7') == 'Settings...'
            assert m.opt('Rainmeter', 'ContextTitle15') == 'Settings file'
            run_action(sk, ini_sections() and open(INI_FILE, encoding='utf-8').read().split('[BtnSettings]')[1].split('\n\n')[0])
            assert m.shown('CrCard') and m.shown('CrDismiss')
            texts = card_texts(sk)
            for expected in ('Settings', 'Open file', 'View', 'Look', 'Wallpaper', 'Mouse', 'Other',
                             'First day of week', 'First hour', 'Last hour', 'Hide empty hours',
                             'Defaults', 'Cancel', 'Save'):
                assert expected in texts, (expected, texts)
            g.CardClose()
            assert not m.shown('CrCard') and not m.shown('CrDismiss')
            sk.check_clean()
        finally:
            sk.close()


def test_settings_every_tab_fits():
    for lang in ('en', 'it'):
        for w, h in ((800, 440), (1400, 800)):
            sk = Skin(Language=lang, Width=w, Height=h,
                      IcalUrl2='https://example.com/2.ics', IcalUrl3='https://example.com/3.ics')
            try:
                sk.start(2027, 3, 3, 12)
                m, g = sk.mock, sk.g
                g.Settings()
                for tab in ('view', 'look', 'wallpaper', 'mouse', 'other'):
                    g.SettingsTab(tab)
                    shown_h = int(g._WC.edit.shownH or h)
                    cx, cy = int(m.opt('CrCard', 'X')) + 12, int(m.opt('CrCard', 'Y')) + 12
                    cw, ch = int(m.opt('CrCard', 'W')) - 24, int(m.opt('CrCard', 'H')) - 24
                    assert cx >= 0 and cy >= 0 and cx + cw <= w and cy + ch <= shown_h, (lang, w, h, tab, cx, cy, cw, ch, shown_h)
                    for (meter, opt), val in m.options.items():
                        if opt in ('X', 'Y', 'W', 'H'):
                            assert re.match(r'^-?\d+$', str(val)), (lang, w, h, tab, meter, opt, val)
                    sk.check_clean()
            finally:
                sk.close()


def test_settings_toggle_and_save():
    sk = create_skin()
    try:
        m, g = sk.mock, sk.g
        private = os.path.join(sk.dir, '@Resources') + os.sep + 'Private.inc'
        assert m.shown('CrNew')
        g.Settings()
        g.SettingsTab('mouse')
        m.bangs.clear()
        g.SettingsToggle('ShowCreateButton')
        assert not m.shown('CrNew')
        assert ['!SetVariable', 'ShowCreateButton', '0'] in m.bangs
        assert not [b for b in m.bangs if b[0] == '!WriteKeyValue']
        g.SettingsSave()
        assert not m.shown('CrCard') and not m.shown('CrNew')
        assert ['!WriteKeyValue', 'Variables', 'ShowCreateButton', '0', private] in m.bangs
        assert not [b for b in m.bangs if b[0] == '!Refresh']
        sk.check_clean()
    finally:
        sk.close()


def test_settings_number_step_and_clamping():
    sk = Skin(BgOpacity='90', StartHour='8', EndHour='10')
    try:
        m, g = sk.mock, sk.g
        sk.start(2027, 3, 3, 12)
        g.Settings()
        g.SettingsTab('wallpaper')
        # Left half steps down by 5 (90 -> 85, alpha 217); right half steps up by 5 (85 -> 90, alpha 230)
        g.SettingsStep('BgOpacity', 10)
        assert 'Fill Color 255,255,255,217 |' in m.opt('BG', 'Shape'), m.opt('BG', 'Shape')
        g.SettingsStep('BgOpacity', 70)
        assert 'Fill Color 255,255,255,230 |' in m.opt('BG', 'Shape')
        # Wheel steps (+1 / -1) and clamps at 0 and 100
        g.SettingsStep('BgOpacity', 1)
        assert 'Fill Color 255,255,255,242 |' in m.opt('BG', 'Shape')
        for _ in range(5):
            g.SettingsStep('BgOpacity', 1)
        assert g._WC.edit.card['values']['BgOpacity'] == 100
        assert 'Fill Color 255,255,255,255 |' in m.opt('BG', 'Shape')
        for _ in range(25):
            g.SettingsStep('BgOpacity', -1)
        assert g._WC.edit.card['values']['BgOpacity'] == 0
        assert 'Fill Color 255,255,255,1 |' in m.opt('BG', 'Shape')
        # StartHour cannot reach EndHour
        g.SettingsTab('view')
        for _ in range(20):
            g.SettingsStep('StartHour', 1)
            assert g._WC.edit.card['values']['StartHour'] < g._WC.edit.card['values']['EndHour']
        assert g._WC.edit.card['values']['StartHour'] == 22 and g._WC.edit.card['values']['EndHour'] == 23
        g.SettingsStep('EndHour', 1)
        g.SettingsStep('StartHour', 1)
        assert g._WC.edit.card['values']['StartHour'] == 23 and g._WC.edit.card['values']['EndHour'] == 24
        g.SettingsStep('StartHour', 1)
        assert g._WC.edit.card['values']['StartHour'] == 23 and g._WC.edit.card['values']['EndHour'] == 24
        sk.check_clean()
    finally:
        sk.close()


def test_settings_choice_and_color():
    sk = Skin(EventColor1='12,34,56,255')
    try:
        m, g = sk.mock, sk.g
        sk.start(2027, 3, 3, 12)
        g.Settings()
        g.SettingsTab('look')
        # Custom color shows "Custom" until a Google color is picked
        assert 'Custom ▾' in card_texts(sk), card_texts(sk)
        g.CardCycle('set:EventColor1', 1)
        assert [g._WC.cfg.colors[1][k] for k in (1, 2, 3)] == [213, 0, 0]
        assert 'Tomato ▾' in card_texts(sk)
        assert 'Custom ▾' not in card_texts(sk)
        # Theme picker menu lists Light and Dark, and picking 2 switches to dark live
        g.CardMenu('set:Theme')
        assert 'Light' in card_texts(sk) and 'Dark' in card_texts(sk)
        g.CardPick(2)
        assert 'Fill Color 30,31,32,255' in m.opt('BG', 'Shape'), m.opt('BG', 'Shape')
        sk.check_clean()
    finally:
        sk.close()


def test_settings_cancel_restores():
    fresh = Skin()
    try:
        fresh.start(2027, 3, 3, 12)
        expected_bg = fresh.mock.opt('BG', 'Shape')
        expected_day = fresh.mock.opt('DayNum0', 'FontColor')
    finally:
        fresh.close()

    sk = Skin()
    try:
        m, g = sk.mock, sk.g
        sk.start(2027, 3, 3, 12)
        g.Settings()
        g.SettingsTab('look')
        g.CardMenu('set:Theme'); g.CardPick(2)
        g.SettingsTab('wallpaper')
        g.SettingsStep('BgOpacity', -1)
        g.SettingsTab('mouse')
        g.SettingsToggle('ShowCreateButton')
        assert not m.shown('CrNew') and m.opt('BG', 'Shape') != expected_bg
        g.CardClose()
        # Every variable restored, layout matches fresh skin, nothing written
        last_vars = {}
        for b in m.bangs:
            if b[0] == '!SetVariable':
                last_vars[b[1]] = b[2]
        assert last_vars['Theme'] == 'light'
        assert last_vars['BgOpacity'] == '100'
        assert last_vars['ShowCreateButton'] == '1'
        assert m.shown('CrNew')
        assert m.opt('BG', 'Shape') == expected_bg
        assert m.opt('DayNum0', 'FontColor') == expected_day
        assert not [b for b in m.bangs if b[0] == '!WriteKeyValue']
        sk.check_clean()
    finally:
        sk.close()


def test_settings_refresh_and_bang_classes():
    sk = Skin()
    try:
        m, g = sk.mock, sk.g
        os.makedirs(os.path.join(sk.dir, '@Resources', 'ZOrder'), exist_ok=True)
        private = os.path.join(sk.dir, '@Resources') + os.sep + 'Private.inc'
        sk.start(2027, 3, 3, 12)
        g.Settings()
        g.SettingsTab('other')
        m.bangs.clear()
        g.SettingsStep('FontSize', 1)
        assert not [b for b in m.bangs if b[0] == '!SetVariable']
        assert 'Applied after Save (the skin reloads)' in card_texts(sk)
        g.CardMenu('set:ZPos'); g.CardPick(4)  # Topmost (1)
        assert ['!ZPos', '1'] in m.bangs
        g.SettingsToggle('KeepDialogsOnTop')
        assert os.path.exists(os.path.join(sk.dir, '@Resources', 'ZOrder', 'NoZOrder.txt'))
        g.SettingsSave()
        assert ['!WriteKeyValue', 'Variables', 'FontSize', '9.5', private] in m.bangs
        assert ['!WriteKeyValue', 'Variables', 'ZPos', '1', private] in m.bangs
        assert m.bangs[-1] == ['!Refresh']
        sk.check_clean()
    finally:
        sk.close()


def test_settings_defaults():
    sk = Skin()
    try:
        m, g = sk.mock, sk.g
        sk.start(2027, 3, 3, 12)
        private = os.path.join(sk.dir, '@Resources', 'Private.inc')
        kept = (b'[Variables]\r\nIcalUrl1=https://calendar.google.com/x\r\n'
                b'TasksToken=secret\r\nWidth=1100\r\nView=month\r\nMinimized=0\r\n')
        open(private, 'wb').write(kept + b'Theme=dark\r\nBgOpacity=80\r\nFontSize=10.5\r\n')
        g.Settings()
        g.SettingsDefaults()
        assert 'Reset every setting?' in card_texts(sk) and 'Yes' in card_texts(sk) and 'No' in card_texts(sk)
        g.SettingsDefaults(0)
        assert 'Reset every setting?' not in card_texts(sk) and 'Defaults' in card_texts(sk)
        m.bangs.clear()
        g.SettingsDefaults(1)
        assert open(private, 'rb').read() == kept
        assert m.bangs[-1] == ['!Refresh']
        sk.check_clean()
    finally:
        sk.close()


def test_settings_view_is_not_reset_and_language_live():
    sk = Skin()
    try:
        m, g = sk.mock, sk.g
        sk.start(2027, 3, 3, 12)
        g.SetView('month')
        assert m.shown('MHit1')
        g.Settings()
        g.SettingsTab('other')
        g.SettingsToggle('PlaceSuggestions')
        # Month view is kept after edit.reloadSettings()
        assert m.shown('MHit1')
        # Switch language to Italian live
        g.SettingsTab('look')
        g.CardMenu('set:Language'); g.CardPick(2)
        texts = card_texts(sk)
        for it_lbl in ('Impostazioni', 'Vista', 'Aspetto', 'Sfondo', 'Altro', 'Predefiniti', 'Salva'):
            assert it_lbl in texts, (it_lbl, texts)
        assert m.opt('CalAppTitle', 'Text') == 'Calendario'
        assert m.opt('Rainmeter', 'ContextTitle7') == 'Impostazioni...'
        assert m.opt('Rainmeter', 'ContextTitle15') == 'File delle impostazioni'
        sk.check_clean()
    finally:
        sk.close()


def test_settings_minimize_and_pools():
    sk = Skin(WORKAREAX='0', WORKAREAY='0', WORKAREAWIDTH='1536', WORKAREAHEIGHT='816')
    try:
        m, g = sk.mock, sk.g
        sk.start(2027, 3, 3, 12)
        secs = ini_sections()
        for k in range(21, 61):
            assert ('CrTx%d' % k) in secs
        assert g._WC.edit.CR_TX == 60
        # Minimize while panel is open undoes preview
        g.Settings()
        g.SettingsTab('mouse')
        g.SettingsToggle('ShowCreateButton')
        assert m.vars['ShowCreateButton'] == '0'
        g.Minimize()
        assert m.shown('MiniBg') and not m.shown('CrCard')
        assert m.vars['ShowCreateButton'] == '1'
        # Settings() while minimized restores first
        g.Settings()
        assert not m.shown('MiniBg') and m.shown('CrCard') and m.shown('CrNew')
        sk.check_clean()
    finally:
        sk.close()


def test_auto_move_overdue_setting_and_midnight():
    sk = overdue_skin(('a', '20270303'), AutoMoveOverdue='1')
    try:
        m, g = sk.mock, sk.g
        # On 2027-03-03 the task is due today, so nothing moves
        assert g._WC.edit.overdueN == 0
        assert not m.shown('BtnUndo')
        # Midnight passes -> 2027-03-04: Update() automatically moves the task to today
        sk.at(2027, 3, 4, 0, 1, 0)
        g.Update()
        assert g._WC.edit.overdueN == 0
        assert m.shown('BtnUndo')
        assert g._WC.edit.pending['label'] == '1 task moved to today'
        sk.check_clean()
    finally:
        sk.close()

    # Default (AutoMoveOverdue=0) does not auto-move; enabling it in Settings and saving moves it
    sk2 = overdue_skin(('a', '20270302'))
    try:
        m, g = sk2.mock, sk2.g
        assert g._WC.edit.overdueN == 1
        assert not m.shown('BtnUndo')
        g.Settings()
        g.SettingsTab('other')
        g.SettingsToggle('AutoMoveOverdue')
        # Still not moved while the Settings card is open (user might Cancel)
        assert g._WC.edit.overdueN == 1
        g.SettingsSave()
        # Moved immediately after Save
        assert g._WC.edit.overdueN == 0
        assert m.shown('BtnUndo')
        sk2.check_clean()
    finally:
        sk2.close()


def test_lua_main_chunk_has_room_for_locals():
    # Lua 5.1 allows 200 local variables per function, the main chunk included: past it
    # Rainmeter refuses the whole script (and a press on the empty skin then moves it).
    # Keep some room: new helpers go inside a do ... end block or into a table.
    src = read_lua_source()
    room = 0
    while room < 15:
        try:
            LuaRuntime().compile(src + '\nlocal ' + ','.join('_room%d' % i for i in range(room + 1)) + '\n')
        except Exception:
            break
        room += 1
    assert room >= 15, 'only %d more locals fit in the main chunk of Calendar.lua' % room


def test_detail_card_buttons_wrap_within_card():
    def check_buttons(lang, labels):
        sk = edit_skin(Language=lang)
        try:
            m = sk.mock
            open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
            card_x = float(m.opt('CrCard', 'X')) + 12
            card_y = float(m.opt('CrCard', 'Y')) + 12
            card_w = float(m.opt('CrCard', 'W')) - 24
            card_h = float(m.opt('CrCard', 'H')) - 24
            boxes = {}
            for lbl in labels:
                meter = card_el(sk, lbl)
                cx = float(m.opt(meter, 'X'))
                cy = float(m.opt(meter, 'Y'))
                w = float(m.opt(meter, 'W'))
                h = float(m.opt(meter, 'H'))
                x0, x1 = cx - w / 2, cx + w / 2
                y0, y1 = cy - h / 2, cy + h / 2
                assert x0 >= card_x and x1 <= card_x + card_w, (lang, lbl, x0, x1, card_x, card_x + card_w)
                assert y0 >= card_y and y1 <= card_y + card_h, (lang, lbl, y0, y1, card_y, card_y + card_h)
                boxes[lbl] = (x0, y0, x1, y1)
            for i, a in enumerate(labels):
                ax0, ay0, ax1, ay1 = boxes[a]
                for b in labels[i + 1:]:
                    bx0, by0, bx1, by1 = boxes[b]
                    overlap_x = ax0 < bx1 and bx0 < ax1
                    overlap_y = ay0 < by1 and by0 < ay1
                    assert not (overlap_x and overlap_y), (lang, a, boxes[a], b, boxes[b])
            sk.g.CardClose()
            sk.check_clean()
            return boxes
        finally:
            sk.close()

    en = check_buttons('en', ('Open in Google', 'Open link', 'Duplicate', 'Countdown', 'Edit', 'Delete'))
    # Countdown wraps onto the next row and shares it with Edit / Delete
    assert en['Countdown'][1] > en['Open in Google'][1]
    assert en['Countdown'][1] == en['Edit'][1] == en['Delete'][1]

    it = check_buttons('it', ('Apri in Google', 'Apri link', 'Duplica', 'Conto alla rovescia', 'Modifica', 'Elimina'))
    assert it['Conto alla rovescia'][1] > it['Apri in Google'][1]
    assert it['Conto alla rovescia'][1] == it['Modifica'][1] == it['Elimina'][1]


def test_undo_drag_and_resize_event_and_task():
    sk = edit_skin(Language='it')
    try:
        m, g = sk.mock, sk.g
        os.makedirs(os.path.join(sk.dir, '@Resources', 'ZOrder'), exist_ok=True)
        undo_path = os.path.join(sk.dir, '@Resources', 'ZOrder', 'Undo.txt')
        redo_path = os.path.join(sk.dir, '@Resources', 'ZOrder', 'Redo.txt')
        assert not m.shown('BtnUndo') and not m.shown('BtnRedo') and not m.shown('ToastBg')
        assert not os.path.exists(undo_path) and not os.path.exists(redo_path)

        # 1. Drag a timed event ("Lezione") from Wednesday 10:00 to Friday 11:45
        i = event_meter(sk, 'Lezione')
        s0 = clock_of(utc(2027, 3, 3, 10))
        h0 = int(s0[:2])
        g.DragEvent(i, 0)
        g.DragOver(4)
        k = slot_of(sk, '%02d:45' % (h0 + 1))
        g.DragSlot(k)
        g.DragSlotDrop(k)
        assert list(event_meters(sk, 'Lezione')) == [4]
        assert m.shown('ToastBg') and 'Evento spostato' in m.opt('ToastTx', 'Text')
        assert m.opt('ToastAct', 'Text') == 'Annulla'
        assert m.shown('BtnUndo') and 'Annulla' in m.opt('BtnUndoTxt', 'Text')
        assert 'ItemUndo()' in m.opt('BtnUndo', 'LeftMouseUpAction')
        assert 'Lezione' in sk.tip('BtnUndo') and 'Ctrl+Z' in sk.tip('BtnUndo')
        assert m.shown('BtnRedo') and 'Ripristina' in m.opt('BtnRedoTxt', 'Text')
        assert m.opt('BtnRedo', 'LeftMouseUpAction') == '' and not sk.tip('BtnRedo')
        undo_x, redo_x = int(m.opt('BtnUndo', 'X')), int(m.opt('BtnRedo', 'X'))
        assert undo_x + int(m.opt('BtnUndo', 'W')) < redo_x
        assert os.path.exists(undo_path) and not os.path.exists(redo_path)

        # Finish the move request to Google, then let the 8s toast expire
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        sk.at(2027, 3, 3, 10, 0, 10)
        g.Tick()
        assert not m.shown('ToastBg')
        # Toolbar Undo button and Undo.txt (Ctrl+Z) remain available even after the toast disappears!
        assert m.shown('BtnUndo') and 'ItemUndo()' in m.opt('BtnUndo', 'LeftMouseUpAction')
        assert os.path.exists(undo_path) and not os.path.exists(redo_path)

        # Undo restores "Lezione" back to Wednesday at 10:00 and sends the reverse moveevent to Google
        m.bangs.clear()
        g.ItemUndo()
        assert list(event_meters(sk, 'Lezione')) == [2]
        assert task_params(sk) == ['-s -f -L -m 30 ' + SCRIPT_URL + '?action=moveevent&cal=me%40example.com'
                                   '&uid=abc123%40google.com&start=2027-03-03T10%3A00%3A00Z&end=2027-03-03T11%3A00%3A00Z']
        # Undo disables and Redo activates in place (buttons do not shift under the mouse)
        assert m.shown('BtnUndo') and m.opt('BtnUndo', 'LeftMouseUpAction') == '' and not os.path.exists(undo_path)
        assert m.shown('BtnRedo') and 'ItemRedo()' in m.opt('BtnRedo', 'LeftMouseUpAction') and os.path.exists(redo_path)
        assert 'Lezione' in sk.tip('BtnRedo') and 'Ctrl+Y' in sk.tip('BtnRedo')
        assert int(m.opt('BtnUndo', 'X')) == undo_x and int(m.opt('BtnRedo', 'X')) == redo_x
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()

        # Redo moves "Lezione" back to Friday 11:45 and re-enables Undo
        m.bangs.clear()
        g.ItemRedo()
        assert list(event_meters(sk, 'Lezione')) == [4]
        assert task_params(sk) == ['-s -f -L -m 30 ' + SCRIPT_URL + '?action=moveevent&cal=me%40example.com'
                                   '&uid=abc123%40google.com&start=2027-03-05T11%3A45%3A00Z&end=2027-03-05T12%3A45%3A00Z']
        assert 'ItemUndo()' in m.opt('BtnUndo', 'LeftMouseUpAction') and os.path.exists(undo_path)
        assert m.opt('BtnRedo', 'LeftMouseUpAction') == '' and not os.path.exists(redo_path)
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()

        # Undo once more so "Lezione" is back on Wednesday 10:00 for the resize test
        m.bangs.clear()
        g.ItemUndo()
        assert list(event_meters(sk, 'Lezione')) == [2]
        assert os.path.exists(redo_path)
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()

        # 2. Resize bottom edge of "Lezione" (clears redo stack), then undo and redo
        i = event_meter(sk, 'Lezione')
        h_orig = int(m.opt('EvBg%d' % i, 'H'))
        g.DragEvent(i, h_orig - 2, 20)
        k_end = slot_of(sk, '%02d:30' % (h0 + 2))
        g.DragSlot(k_end)
        g.DragSlotDrop(k_end)
        assert m.shown('ToastBg') and 'Orario modificato' in m.opt('ToastTx', 'Text')
        assert not os.path.exists(redo_path) and m.opt('BtnRedo', 'LeftMouseUpAction') == ''
        h_big = int(m.opt('EvBg%d' % event_meter(sk, 'Lezione'), 'H'))
        assert h_big > h_orig
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        m.bangs.clear()
        g.ItemUndo()
        assert int(m.opt('EvBg%d' % event_meter(sk, 'Lezione'), 'H')) == h_orig
        assert task_params(sk)[-1].endswith('&start=2027-03-03T10%3A00%3A00Z&end=2027-03-03T11%3A00%3A00Z')
        assert os.path.exists(redo_path) and 'ItemRedo()' in m.opt('BtnRedo', 'LeftMouseUpAction')
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        m.bangs.clear()
        g.ItemRedo()
        assert int(m.opt('EvBg%d' % event_meter(sk, 'Lezione'), 'H')) == h_big
        assert task_params(sk)[-1].endswith('&start=2027-03-03T10%3A00%3A00Z&end=2027-03-03T12%3A45%3A00Z')
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        g.ItemUndo()
        assert int(m.opt('EvBg%d' % event_meter(sk, 'Lezione'), 'H')) == h_orig
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()

        # 3. Drag an all-day event ("Gita") and a task ("Simulazione") in sequence, then undo & redo both (LIFO)
        chips = [j for j in range(1, 71) if m.shown('ADTx%d' % j) and m.opt('ADTx%d' % j, 'Text') == 'Gita']
        assert [chip_col(sk, j) for j in chips] == [3, 4]
        g.DragStart(chips[0])
        g.DragOver(1)
        g.DragDrop(1)
        assert sorted(chip_col(sk, j) for j in range(1, 71) if m.shown('ADTx%d' % j) and m.opt('ADTx%d' % j, 'Text') == 'Gita') == [1, 2]
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()

        t_chip = task_chip(sk)
        t_col0 = chip_col(sk, t_chip)
        assert t_col0 == 2
        g.DragStart(t_chip)
        g.DragOver(2)
        g.DragOver(5)
        g.DragDrop(5)
        assert chip_col(sk, task_chip(sk)) == 5
        assert m.shown('ToastBg') and 'Attività spostata' in m.opt('ToastTx', 'Text')
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()

        # First undo restores the task ("Simulazione") to its original column; BOTH Undo and Redo are active
        m.bangs.clear()
        g.ItemUndo()
        assert chip_col(sk, task_chip(sk)) == t_col0
        assert task_params(sk)[-1].endswith('?action=move&list=L1&task=t-open&due=2027-03-03')
        assert 'ItemUndo()' in m.opt('BtnUndo', 'LeftMouseUpAction') and os.path.exists(undo_path)
        assert 'ItemRedo()' in m.opt('BtnRedo', 'LeftMouseUpAction') and os.path.exists(redo_path)
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()

        # Second undo restores the all-day event ("Gita") to columns 3 and 4
        m.bangs.clear()
        g.ItemUndo()
        assert sorted(chip_col(sk, j) for j in range(1, 71) if m.shown('ADTx%d' % j) and m.opt('ADTx%d' % j, 'Text') == 'Gita') == [3, 4]
        assert task_params(sk)[-1].endswith('?action=moveevent&cal=me%40example.com&uid=trip%40google.com&date=2027-03-04&days=2')
        assert m.opt('BtnUndo', 'LeftMouseUpAction') == '' and not os.path.exists(undo_path)
        assert 'ItemRedo()' in m.opt('BtnRedo', 'LeftMouseUpAction') and os.path.exists(redo_path)
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()

        # First redo moves "Gita" back to columns 1 and 2
        m.bangs.clear()
        g.ItemRedo()
        assert sorted(chip_col(sk, j) for j in range(1, 71) if m.shown('ADTx%d' % j) and m.opt('ADTx%d' % j, 'Text') == 'Gita') == [1, 2]
        assert task_params(sk)[-1].endswith('?action=moveevent&cal=me%40example.com&uid=trip%40google.com&date=2027-03-02&days=2')
        assert os.path.exists(undo_path) and os.path.exists(redo_path)
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()

        # Second redo moves "Simulazione" back to column 5
        m.bangs.clear()
        g.ItemRedo()
        assert chip_col(sk, task_chip(sk)) == 5
        assert task_params(sk)[-1].endswith('?action=move&list=L1&task=t-open&due=2027-03-06')
        assert os.path.exists(undo_path) and not os.path.exists(redo_path)
        assert m.opt('BtnRedo', 'LeftMouseUpAction') == ''
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        sk.check_clean()
    finally:
        sk.close()


def test_redo_delete_overdue_queued_and_narrow_toolbar():
    ini = open(INI_FILE, encoding='utf-8').read()
    for meter in ('BtnRedo', 'BtnRedoTxt'):
        assert 'ItemRedo()' in ini.split('[%s]' % meter)[1].split('\n\n')[0]

    # 1. Pending deletion: Undo restores, Redo re-deletes with UndoSeconds toast, Tick sends delete & hides pair
    sk = edit_skin(Language='en')
    try:
        m, g = sk.mock, sk.g
        zdir = os.path.join(sk.dir, '@Resources', 'ZOrder')
        os.makedirs(zdir, exist_ok=True)
        undo_path = os.path.join(zdir, 'Undo.txt')
        redo_path = os.path.join(zdir, 'Redo.txt')

        def lezione():
            return any(t.startswith('Lezione') for t in sk.event_titles())

        open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        g.ItemDelete('one')
        assert not lezione() and m.shown('ToastBg')
        assert os.path.exists(undo_path) and not os.path.exists(redo_path)

        # Undo brings it back and activates Redo
        g.ItemUndo()
        assert lezione() and not m.shown('ToastBg') and not task_params(sk)
        assert not os.path.exists(undo_path) and os.path.exists(redo_path)
        assert 'Ctrl+Y' in sk.tip('BtnRedo') and 'Event deleted' in sk.tip('BtnRedo')

        # Redo hides it again and restarts the UndoSeconds snackbar without sending yet
        m.bangs.clear()
        g.ItemRedo()
        assert not lezione() and m.shown('ToastBg') and not task_params(sk)
        assert ['!EnableMeasure', 'MeasureTick'] in m.bangs
        assert os.path.exists(undo_path) and not os.path.exists(redo_path)

        # After UndoSeconds, delete is sent and both Undo/Redo buttons disappear (empty stacks)
        sk.at(2027, 3, 3, 8, 0, 10)
        g.Tick()
        assert task_params(sk) and 'action=deleteevent' in task_params(sk)[-1]
        assert not m.shown('BtnUndo') and not m.shown('BtnRedo')
        assert not os.path.exists(undo_path) and not os.path.exists(redo_path)
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()

        # 2. Queued move cancelled by Undo and re-queued by Redo (while an earlier request is in flight)
        i = event_meter(sk, 'Mia riunione')
        s0 = clock_of(utc(2027, 3, 3, 14))
        h0 = int(s0[:2])
        # First move goes in flight (taskBusy)
        g.DragEvent(i, 0)
        g.DragOver(3)
        k1 = slot_of(sk, '%02d:00' % h0)
        g.DragSlot(k1)
        g.DragSlotDrop(k1)
        assert list(event_meters(sk, 'Mia riunione')) == [3]
        # Second move sits in taskQueue behind the first
        i2 = event_meter(sk, 'Mia riunione')
        g.DragEvent(i2, 0)
        g.DragOver(4)
        g.DragSlot(k1)
        g.DragSlotDrop(k1)
        assert list(event_meters(sk, 'Mia riunione')) == [4]
        # Undo cancels the queued second move locally
        g.ItemUndo()
        assert list(event_meters(sk, 'Mia riunione')) == [3]
        assert os.path.exists(redo_path)
        # Redo re-queues the second move
        g.ItemRedo()
        assert list(event_meters(sk, 'Mia riunione')) == [4]
        assert not os.path.exists(redo_path)
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        sk.check_clean()
    finally:
        sk.close()

    # 3. OverdueMove: Undo restores tasks, Redo moves them to today again
    sk = overdue_skin(('a', '20270301'), ('b', '20270302'), Language='it')
    try:
        m, g = sk.mock, sk.g
        g.OverdueMove()
        assert overdue_days(sk)['Task a'] == 3 and overdue_days(sk)['Task b'] == 3
        g.ItemUndo()
        assert overdue_days(sk)['Task a'] == 1 and overdue_days(sk)['Task b'] == 2
        assert m.shown('BtnOverdue') and 'ItemRedo()' in m.opt('BtnRedo', 'LeftMouseUpAction')
        g.ItemRedo()
        assert overdue_days(sk)['Task a'] == 3 and overdue_days(sk)['Task b'] == 3
        assert not m.shown('BtnOverdue') and m.shown('ToastBg')
        sk.at(2027, 3, 3, 8, 0, 10)
        g.Tick()
        assert task_params(sk) and 'action=move' in task_params(sk)[0]
        sk.check_clean()
    finally:
        sk.close()

    # 4. Narrow toolbar compacts BOTH Undo (↶) and Redo (↷) to 32x32 circles with no overlap
    sk = edit_skin(Language='en', Width=980, CountdownDate='2027-04-03', CountdownTitle='Exam')
    try:
        m, g = sk.mock, sk.g
        zdir = os.path.join(sk.dir, '@Resources', 'ZOrder')
        os.makedirs(zdir, exist_ok=True)
        # Stale Undo.txt / Redo.txt are removed on Initialize()
        open(os.path.join(zdir, 'Undo.txt'), 'w').write('WeeklyCalendar')
        open(os.path.join(zdir, 'Redo.txt'), 'w').write('WeeklyCalendar')
        g.Initialize()
        assert not os.path.exists(os.path.join(zdir, 'Undo.txt'))
        assert not os.path.exists(os.path.join(zdir, 'Redo.txt'))

        i = event_meter(sk, 'Lezione')
        s0 = clock_of(utc(2027, 3, 3, 10))
        k = slot_of(sk, '%02d:00' % int(s0[:2]))
        g.DragEvent(i, 0)
        g.DragOver(4)
        g.DragSlot(k)
        g.DragSlotDrop(k)
        assert m.shown('TbCountdownBg')
        assert m.shown('BtnUndo') and m.shown('BtnRedo')
        assert m.opt('BtnUndoTxt', 'Text') == '\u21b6' and int(m.opt('BtnUndo', 'W')) == 32
        assert m.opt('BtnRedoTxt', 'Text') == '\u21b7' and int(m.opt('BtnRedo', 'W')) == 32
        ux, rx = int(m.opt('BtnUndo', 'X')), int(m.opt('BtnRedo', 'X'))
        cd_right = int(m.opt('TbCountdownBg', 'X')) + int(m.opt('TbCountdownBg', 'W'))
        sw_x = int(m.opt('ViewSegBg', 'X'))
        assert cd_right + 16 <= ux and ux + 32 < rx and rx + 32 < sw_x
        sk.check_clean()
    finally:
        sk.close()


def test_task_location_and_task_feature_settings():
    # Task location is stored in Google Tasks notes with a pin line alongside [P1]/[P2],
    # and both TaskPriority and TaskLocation can be toggled from Settings.
    sk = edit_skin(tasks='tasks_v2.ics')
    try:
        g, m = sk.lua.globals(), sk.mock
        ed = g._WC.edit

        # 1. Round-trip encoding/decoding of notes + location + priority (both orders)
        packed = ed.taskNotes('Porta i documenti', 1, 'Via Roma 10')
        assert packed == 'Porta i documenti\n[L: Via Roma 10]\n[P1]', packed
        n1, p1 = ed.prioOf(packed)
        n2, l1 = ed.locOf(n1)
        assert (n2, p1, l1) == ('Porta i documenti', 1, 'Via Roma 10')

        # Reverse order ([P2] before [L: ...]) also decodes cleanly
        rev = 'Note\n[P2]\n[L: Milano]'
        rn1, rp = ed.prioOf(rev)
        rn2, rl = ed.locOf(rn1)
        if not rp and rn2:
            rn2, rp = ed.prioOf(rn2)
        assert (rn2, rp, rl) == ('Note', 2, 'Milano')

        # 2. Creating a task with location and priority encodes both into notes
        g.CreateNew()
        g.CreateType('task')
        assert 'Add location' in card_texts(sk), card_texts(sk)
        ed.card.title = 'Ritirare pacco'
        ed.card.loc = 'Ufficio Postale'
        g.CardMenu('prio')
        g.CardPick(3)  # High priority
        m.bangs.clear()
        g.CreateSave()
        url = task_params(sk)[-1]
        assert 'action=createtask' in url and 'Ufficio%20Postale' in url and '%5BP1%5D' in url, url
        m.measure_values['MeasureTaskAction'] = 'OK new-loc-task'
        g.TaskResult()

        # 3. Turning off TaskLocation and TaskPriority from Settings hides both in forms and cards
        g.Settings()
        g.SettingsTab('other')
        g.SettingsToggle('TaskLocation')
        g.SettingsToggle('TaskPriority')
        g.SettingsSave()
        assert not g._WC.cfg.taskLoc and not g._WC.cfg.taskPrio

        g.CreateNew()
        g.CreateType('task')
        texts = card_texts(sk)
        assert 'Add location' not in texts and 'No priority' not in texts, texts
        g.CardClose()

        # Re-enabling restores them live
        g.Settings()
        g.SettingsTab('other')
        g.SettingsToggle('TaskLocation')
        g.SettingsToggle('TaskPriority')
        g.SettingsSave()
        assert g._WC.cfg.taskLoc and g._WC.cfg.taskPrio
        sk.check_clean()
    finally:
        sk.close()


def test_calendar_date_picker():
    # 1. Duplicate flow (the main use case): pick a day months/years later via the month/year grid
    sk = edit_skin()
    try:
        m, g = sk.mock, sk.g
        day_fn = sk.lua.eval('function(y, m, d) return math.floor(os.time({year=y,month=m,day=d,hour=12}) / 86400) end')
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        g.ItemDuplicate()
        chip = card_el(sk, 'Wed 3 Mar')
        assert m.opt(chip, 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "CardDatePicker()"]'
        press(sk)
        run_action(sk, m.opt(chip, 'LeftMouseUpAction'))
        texts = card_texts(sk)
        assert 'March 2027 ▾' in texts and 'Today' in texts and 'Type' in texts and 'Cancel' in texts, texts
        # Weekday headers respect FirstDay=1 (Monday first)
        wd_start = texts.index('MON')
        assert texts[wd_start:wd_start + 7] == ['MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT', 'SUN']
        # 42 day cells + 3 header + 7 weekdays + 3 footer = 55 texts (fits in CrTx60)
        assert len(texts) == 55, len(texts)
        assert m.opt('CrCard', 'MouseScrollUpAction') == '[!CommandMeasure MeasureScript "DatePickStep(-1)"]'
        assert m.opt('CrCard', 'MouseScrollDownAction') == '[!CommandMeasure MeasureScript "DatePickStep(1)"]'

        # Step months with arrows (and verify year rollover Dec -> Jan -> Dec)
        run_action(sk, m.opt(card_el(sk, '›'), 'LeftMouseUpAction'))
        assert 'April 2027 ▾' in card_texts(sk)
        for _ in range(9):
            g.DatePickStep(1)
        assert 'January 2028 ▾' in card_texts(sk)
        g.DatePickStep(-1)
        assert 'December 2027 ▾' in card_texts(sk)

        # Toggle to 12-month grid, jump a year ahead, pick September 2028, then pick day 15
        run_action(sk, m.opt(card_el(sk, 'December 2027 ▾'), 'LeftMouseUpAction'))
        mtexts = card_texts(sk)
        assert '2027 ▴' in mtexts and 'September' in mtexts and 'January' in mtexts and 'December' in mtexts, mtexts
        run_action(sk, m.opt(card_el(sk, '›'), 'LeftMouseUpAction'))
        assert '2028 ▴' in card_texts(sk)
        run_action(sk, m.opt(card_el(sk, 'September'), 'LeftMouseUpAction'))
        assert 'September 2028 ▾' in card_texts(sk)

        target_day = day_fn(2028, 9, 15)
        day_meter = [mt for mt in ('CrTx%d' % k for k in range(1, 61))
                     if m.shown(mt) and m.opt(mt, 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "DatePickDay(%d)"]' % target_day]
        assert len(day_meter) == 1 and m.opt(day_meter[0], 'Text') == '15'
        assert '15 Sep 2028' in sk.tip(day_meter[0]), sk.tip(day_meter[0])
        run_action(sk, m.opt(day_meter[0], 'LeftMouseUpAction'))
        # Back to form: date chip includes the non-current year 2028, title & times kept
        texts = card_texts(sk)
        assert 'Fri 15 Sep 2028' in texts and 'Lezione' in texts, texts
        assert m.opt('CrCard', 'MouseScrollUpAction') == '[!SetVariable WCPressed 1]'

        # Save creates the duplicated event on 2028-09-15
        g.CreateSave()
        url = task_params(sk)[-1]
        assert 'action=createevent' in url and '2028-09-15' in url, url
        sk.check_clean()
    finally:
        sk.close()

    # 2. Today button, Type button, Cancel button, and Edit form support
    sk = edit_skin(FirstDay='0', Language='it', Theme='dark')
    try:
        m, g = sk.mock, sk.g
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        g.ItemEdit()
        press(sk)
        # Move away from today first, then open picker in Italian with FirstDay=0 (DOM first)
        g.CreateStep(45)
        run_action(sk, m.opt(card_el(sk, 'sab 17 apr'), 'LeftMouseUpAction'))
        texts = card_texts(sk)
        assert 'Aprile 2027 ▾' in texts and 'Oggi' in texts and 'Scrivi' in texts and 'Annulla' in texts, texts
        wd_start = texts.index('DOM')
        assert texts[wd_start:wd_start + 7] == ['DOM', 'LUN', 'MAR', 'MER', 'GIO', 'VEN', 'SAB']
        # Cancel keeps sab 17 apr unchanged
        run_action(sk, m.opt(card_el(sk, 'Annulla'), 'LeftMouseUpAction'))
        assert 'sab 17 apr' in card_texts(sk)
        # Reopen and click Oggi -> returns to Wed 3 Mar (mer 3 mar)
        run_action(sk, m.opt(card_el(sk, 'sab 17 apr'), 'LeftMouseUpAction'))
        run_action(sk, m.opt(card_el(sk, 'Oggi'), 'LeftMouseUpAction'))
        assert 'mer 3 mar' in card_texts(sk)
        # Reopen and click Scrivi -> closes picker and opens MeasureTimeInput
        run_action(sk, m.opt(card_el(sk, 'mer 3 mar'), 'LeftMouseUpAction'))
        m.bangs.clear()
        run_action(sk, m.opt(card_el(sk, 'Scrivi'), 'LeftMouseUpAction'))
        assert ['!CommandMeasure', 'MeasureTimeInput', 'ExecuteBatch 1'] in m.bangs
        m.vars['CreateTime'] = '20/11/2028'
        g.TimeSubmit()
        assert 'lun 20 nov 2028' in card_texts(sk), card_texts(sk)
        # Reopening Type on a non-current year prefills the year too
        press(sk)
        run_action(sk, m.opt(card_el(sk, 'lun 20 nov 2028'), 'RightMouseUpAction'))
        assert m.opt('MeasureTimeInput', 'DefaultValue') == 'lun 20 nov 2028'
        g.TimeInputClosed()
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()


def test_duration_picker_and_parser():
    sk = create_skin()
    try:
        m, g = sk.mock, sk.g
        parse = sk.lua.eval('function(t) return _WC.edit.parseDuration(t) end')
        for text, want in [
            ('4h', 240), ('4 h', 240), ('4 ore', 240), ('1 ora', 60), ('2hrs', 120), ('1 hour', 60),
            ('1.5h', 90), ('1,5h', 90), ('2.25 ore', 135), ('1.5', 90), ('0.5', 30),
            ('4', 240), ('1', 60), ('9', 540), ('10', 10), ('45', 45), ('90', 90), ('120', 120),
            ('4h 30m', 270), ('4h30m', 270), ('4h30', 270), ('4h 30', 270), ('4 ore e 20 minuti', 260),
            ('1 ora e 15', 75), ('2h 5m', 125), ('1h 30 min.', 90), ('2h 0m', 120), ('0h 45m', 45),
            ('4:30', 270), ('0:45', 45), ('1:05', 65), ('45m', 45), ('90 min', 90), ('90 minuti', 90),
            ('15 minutes', 15), ('+4h', 240), ('24h', 1440),
            ('', None), ('0', None), ('0h', None), ('0m', None), ('0:00', None), ('-1h', None),
            ('25h', None), ('1500m', None), ('4:60', None), ('4h 75', None), ('2h 3h', None),
            ('10m 20m', None), ('abc', None), ('1.5m', None),
        ]:
            assert parse(text) == want, (text, parse(text), want)

        # Create form: Duration chip appears on the All day row for timed events
        g.CreateAt(2, zone_y(sk, 2, '10:00'))  # 10:00 - 11:00
        texts = card_texts(sk)
        assert 'Duration' in texts and '1h' in texts, texts
        chip = card_el(sk, '1h')
        assert m.opt(chip, 'LeftMouseUpAction') == '[!CommandMeasure MeasureScript "CardDurationPicker()"]'
        assert m.opt(chip, 'RightMouseUpAction') == '[!CommandMeasure MeasureScript "CardTime(\'dur\')"]'
        assert m.opt(chip, 'MouseScrollUpAction') == '[!CommandMeasure MeasureScript "CreateAdjust(\'dur\', 1)"]'

        # Left-click opens the visual Duration Picker with live preview, presets, and custom steppers
        press(sk)
        run_action(sk, m.opt(chip, 'LeftMouseUpAction'))
        ptexts = card_texts(sk)
        for want in ('Duration', '10:00 – 11:00', '15m', '30m', '45m', '1h', '1h 30m', '2h', '4h', '8h',
                     'Hours', 'Minutes', '1 h', '00 m', '00m', '10m', '15m', '20m', '30m', '45m',
                     'Type', 'Cancel', 'Apply'):
            assert want in ptexts, (want, ptexts)
        assert sk.tip(card_el(sk, '4h')) == '10:00 – 14:00'

        # Clicking a preset (4h) applies immediately and updates end time + draft
        run_action(sk, m.opt(card_el(sk, '4h'), 'LeftMouseUpAction'))
        texts = card_texts(sk)
        assert '10:00' in texts and '14:00' in texts and '4h' in texts, texts
        assert m.opt('CrDraftTx', 'Text').endswith('10:00 – 14:00'), m.opt('CrDraftTx', 'Text')

        # Reopen picker, combine custom hours + minutes (3h 25m) -> live preview updates; Cancel reverts
        press(sk)
        run_action(sk, m.opt(card_el(sk, '4h'), 'LeftMouseUpAction'))
        assert '10:00 – 14:00' in card_texts(sk)
        g.DurPickHours(-1)           # 3h 00m
        g.DurPickSetMin(20)          # 3h 20m
        g.DurPickMins(5)             # 3h 25m
        ptexts = card_texts(sk)
        assert '10:00 – 13:25' in ptexts and '3 h' in ptexts and '25 m' in ptexts, ptexts
        run_action(sk, m.opt(card_el(sk, 'Cancel'), 'LeftMouseUpAction'))
        assert '14:00' in card_texts(sk) and '4h' in card_texts(sk)

        # Reopen picker, set 2h 45m and click Apply -> updates end time to 12:45 and chip to 2h 45m
        press(sk)
        run_action(sk, m.opt(card_el(sk, '4h'), 'LeftMouseUpAction'))
        g.DurPickHours(-2)           # 2h 00m
        g.DurPickSetMin(45)          # 2h 45m
        assert '10:00 – 12:45' in card_texts(sk)
        run_action(sk, m.opt(card_el(sk, 'Apply'), 'LeftMouseUpAction'))
        texts = card_texts(sk)
        assert '10:00' in texts and '12:45' in texts and '2h 45m' in texts, texts
        assert m.opt('CrDraftTx', 'Text').endswith('10:00 – 12:45')

        # Mouse wheel on the duration chip adjusts +-15m
        g.CreateAdjust('dur', 1)
        assert '13:00' in card_texts(sk) and '3h' in card_texts(sk)

        # Right-click on the duration chip opens MeasureTimeInput prefilled with "3h"
        press(sk)
        m.bangs.clear()
        run_action(sk, m.opt(card_el(sk, '3h'), 'RightMouseUpAction'))
        assert ['!CommandMeasure', 'MeasureTimeInput', 'ExecuteBatch 1'] in m.bangs
        assert m.opt('MeasureTimeInput', 'DefaultValue') == '3h'
        m.vars['CreateTime'] = '4h 15m'
        g.TimeSubmit()
        assert '14:15' in card_texts(sk) and '4h 15m' in card_texts(sk), card_texts(sk)

        # End-time box also accepts relative "+duration" shorthand (e.g. "+1h 30m")
        press(sk)
        run_action(sk, m.opt(card_el(sk, '14:15'), 'LeftMouseUpAction'))
        m.vars['CreateTime'] = '+1h 30m'
        g.TimeSubmit()
        assert '11:30' in card_texts(sk) and '1h 30m' in card_texts(sk), card_texts(sk)

        # Late start (22:00): presets exceeding 24:00 are disabled and typing clamps to 24:00
        press(sk)
        run_action(sk, m.opt(card_el(sk, '10:00'), 'LeftMouseUpAction'))
        m.vars['CreateTime'] = '22:00'
        g.TimeSubmit()
        press(sk)
        run_action(sk, m.opt(card_el(sk, '1h 30m'), 'LeftMouseUpAction'))
        p4 = card_el(sk, '4h')
        assert m.opt(p4, 'LeftMouseUpAction') == '[!SetVariable WCPressed 1]'
        assert sk.tip(p4) == 'Exceeds 24:00'
        # Presets within remaining day still work (2h -> 24:00)
        run_action(sk, m.opt(card_el(sk, '2h'), 'LeftMouseUpAction'))
        assert '22:00' in card_texts(sk) and '24:00' in card_texts(sk) and '2h' in card_texts(sk)

        # Task and All day hide the duration control
        g.CreateToggleAllDay()
        assert 'Duration' not in card_texts(sk)
        g.CreateToggleAllDay()
        assert 'Duration' in card_texts(sk)
        g.CreateType('task')
        assert 'Duration' not in card_texts(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()

    # Edit form in Italian + dark theme: non-recurring event AND recurring event (no All day row)
    sk = edit_skin(Language='it', Theme='dark')
    try:
        m, g = sk.mock, sk.g
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Lezione'))
        g.ItemEdit()
        texts = card_texts(sk)
        assert 'Durata' in texts and '1h' in texts, texts
        press(sk)
        run_action(sk, m.opt(card_el(sk, '1h'), 'LeftMouseUpAction'))
        ptexts = card_texts(sk)
        for want in ('Durata', 'Ore', 'Minuti', 'Scrivi', 'Annulla', 'Applica'):
            assert want in ptexts, (want, ptexts)
        # Type button inside duration picker opens MeasureTimeInput and saves 2h 30m
        m.bangs.clear()
        run_action(sk, m.opt(card_el(sk, 'Scrivi'), 'LeftMouseUpAction'))
        assert ['!CommandMeasure', 'MeasureTimeInput', 'ExecuteBatch 1'] in m.bangs
        m.vars['CreateTime'] = '2 ore e 30 min'
        g.TimeSubmit()
        assert '2h 30m' in card_texts(sk), card_texts(sk)
        h0 = int(clock_of(utc(2027, 3, 3, 10))[:2])
        g.ItemSave()
        url = task_params(sk)[-1]
        assert 'end=' + enc(utc_of_local(2027, 3, 3, h0 + 2, 30)) in url, url

        # Recurring event edit (All day is hidden, dedicated Duration row is shown)
        open_card(sk, 'EvBg%d' % event_meter(sk, 'Daily'))
        g.ItemEdit()
        texts = card_texts(sk)
        assert 'Tutto il giorno' not in texts and 'Durata' in texts and '30m' in texts, texts
        press(sk)
        run_action(sk, m.opt(card_el(sk, '30m'), 'LeftMouseUpAction'))
        run_action(sk, m.opt(card_el(sk, '1h 30m'), 'LeftMouseUpAction'))
        assert '1h 30m' in card_texts(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()


def test_delete_recurring_following_events():
    v4_ics = open(os.path.join(FIXTURES, 'tasks_v3.ics'), encoding='utf-8').read().replace('X-WC-VERSION:3', 'X-WC-VERSION:4')
    v5_ics = open(os.path.join(FIXTURES, 'tasks_v3.ics'), encoding='utf-8').read().replace('X-WC-VERSION:3', 'X-WC-VERSION:5')
    # Script v4: hides "This and following events", shows update hint, ignores ItemDelete('following')
    sk = edit_skin(TasksToken='t')
    try:
        m, g = sk.mock, sk.g
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics'), 'w', encoding='utf-8', newline='').write(v4_ics)
        g.Reload(3)
        assert g._WC.edit.scriptV == 4
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[2])
        g.ItemDeleteAsk(1)
        texts = card_texts(sk)
        assert 'This event' in texts and 'All events' in texts and 'Cancel' in texts, texts
        assert 'This and following events' not in texts, texts
        assert any('update the Tasks script' in t.replace('#CRLF#', ' ') for t in texts), texts
        g.ItemDelete('following')
        assert sorted(event_meters(sk, 'Daily')) == [0, 1, 2, 3, 4] and not task_params(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()

    # Script v5: EN and IT layout bounds (no overflow or overlap)
    for lang, labels in (
        ('en', ('This event', 'This and following events', 'All events', 'Cancel')),
        ('it', ('Questo evento', 'Questo e i successivi', 'Tutti gli eventi', 'Annulla')),
    ):
        sk = edit_skin(Language=lang, TasksToken='t')
        try:
            m, g = sk.mock, sk.g
            open(os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics'), 'w', encoding='utf-8', newline='').write(v5_ics)
            g.Reload(3)
            open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[2])
            g.ItemDeleteAsk(1)
            texts = card_texts(sk)
            for lbl in labels:
                assert lbl in texts, (lang, lbl, texts)
            assert not any('Tasks script' in t or 'script Tasks' in t for t in texts), texts
            card_x = float(m.opt('CrCard', 'X')) + 12
            card_y = float(m.opt('CrCard', 'Y')) + 12
            card_w = float(m.opt('CrCard', 'W')) - 24
            card_h = float(m.opt('CrCard', 'H')) - 24
            boxes = []
            for lbl in labels:
                meter = card_el(sk, lbl)
                cx, cy = float(m.opt(meter, 'X')), float(m.opt(meter, 'Y'))
                w, h = float(m.opt(meter, 'W')), float(m.opt(meter, 'H'))
                x0, x1, y0, y1 = cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2
                assert x0 >= card_x and x1 <= card_x + card_w, (lang, lbl, x0, x1, card_x, card_x + card_w)
                assert y0 >= card_y and y1 <= card_y + card_h, (lang, lbl, y0, y1, card_y, card_y + card_h)
                boxes.append((lbl, x0, y0, x1, y1))
            for i, (la, ax0, ay0, ax1, ay1) in enumerate(boxes):
                for lb, bx0, by0, bx1, by1 in boxes[i + 1:]:
                    assert not (ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1), (lang, la, lb)
            g.CardClose()
            sk.check_clean()
        finally:
            sk.close()

    # Script v5: end-to-end delete following, Undo/Redo, multi-week hiding, feed reconciliation, error rollback
    unbounded_ics = EDIT_ICS.replace('RRULE:FREQ=DAILY;COUNT=5', 'RRULE:FREQ=DAILY')
    sk = edit_skin(TasksToken='t')
    try:
        m, g = sk.mock, sk.g
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(unbounded_ics)
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics'), 'w', encoding='utf-8', newline='').write(v5_ics)
        g.Reload(1)
        g.Reload(3)
        assert sorted(event_meters(sk, 'Daily')) == [0, 1, 2, 3, 4, 5, 6]
        # Edit Thu locally first: deleting following from Wed must still hide Thu
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[3])
        g.ItemEdit()
        m.vars['CreateTitle'] = 'Daily Thu'
        g.ItemSave()
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        # Delete this and following starting Wed (col 2)
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[2])
        g.ItemDeleteAsk(1)
        run_action(sk, m.opt(card_el(sk, 'This and following events'), 'LeftMouseUpAction'))
        assert sorted(event_meters(sk, 'Daily')) == [0, 1]
        assert not event_meters(sk, 'Daily Thu')
        # Undo restores Wed..Sun (and Thu's local edit) without sending
        sent_before = len(task_params(sk))
        g.ItemUndo()
        assert sorted(event_meters(sk, 'Daily')) == [0, 1, 2, 3, 4, 5, 6]
        assert len(task_params(sk)) == sent_before
        # Redo hides Wed..Sun again and sends scope=following after UndoSeconds
        g.ItemRedo()
        assert sorted(event_meters(sk, 'Daily')) == [0, 1]
        sk.at(2027, 3, 3, 8, 0, 9)
        g.Tick()
        assert task_params(sk)[-1] == ('-s -f -L -m 30 ' + SCRIPT_URL + '?action=deleteevent&cal=me%40example.com'
                                       '&uid=rec%40google.com&orig=2027-03-03T09%3A00%3A00Z&scope=following&token=t')
        m.measure_values['MeasureTaskAction'] = 'OK'
        g.TaskResult()
        # Future weeks are also hidden until feed updates
        g.ShiftWeek(1)
        assert event_meters(sk, 'Daily') == {}
        g.ShiftWeek(-1)
        assert sorted(event_meters(sk, 'Daily')) == [0, 1]
        # Stale feed reload keeps edit.changes entry alive
        g.Reload(1)
        assert sorted(event_meters(sk, 'Daily')) == [0, 1]
        # Updated feed (with UNTIL) reconciles and drops local override cleanly
        truncated_ics = unbounded_ics.replace('RRULE:FREQ=DAILY', 'RRULE:FREQ=DAILY;UNTIL=20270303T085959Z')
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(truncated_ics)
        g.Reload(1)
        assert sorted(event_meters(sk, 'Daily')) == [0, 1]
        assert g._WC.edit.changes['1\x01rec@google.com\x01>'] is None
        # Server refusal rolls back cleanly
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[1])
        g.ItemDeleteAsk(1)
        g.ItemDelete('following')
        assert sorted(event_meters(sk, 'Daily')) == [0]
        sk.at(2027, 3, 3, 8, 0, 20)
        g.Tick()
        m.measure_values['MeasureTaskAction'] = 'ERROR Backend Error'
        g.TaskResult()
        assert sorted(event_meters(sk, 'Daily')) == [0, 1]
        sk.check_clean()
    finally:
        sk.close()


def test_google_script_delete_following():
    node = shutil.which('node')
    if not node:
        print('      (skipped: node not installed)')
        return
    import json
    import subprocess
    script = open(os.path.join(ROOT, 'tools', 'GoogleTasksFeed.gs'), encoding='utf-8').read()
    harness = script + r"""
var calls = [];
var PropertiesService = { getScriptProperties: function () { return { getProperty: function () { return null; } }; } };
var ContentService = { MimeType: { ICAL: 'ical' }, createTextOutput: function (s) {
  return { text: s, setMimeType: function () { return this; } }; } };
var EVENTS = {
  'timed@google.com': [{ id: 't1', iCalUID: 'timed@google.com',
    recurrence: ['RRULE:FREQ=DAILY;COUNT=10', 'EXDATE;TZID=Europe/Rome:20270302T100000'],
    start: { dateTime: '2027-03-01T10:00:00+01:00', timeZone: 'Europe/Rome' },
    end: { dateTime: '2027-03-01T10:30:00+01:00', timeZone: 'Europe/Rome' } }],
  'until@google.com': [{ id: 'u1', iCalUID: 'until@google.com',
    recurrence: ['RRULE:FREQ=WEEKLY;UNTIL=20271231T235959Z;BYDAY=MO,WE'],
    start: { dateTime: '2027-03-01T10:00:00+01:00', timeZone: 'Europe/Rome' },
    end: { dateTime: '2027-03-01T11:00:00+01:00', timeZone: 'Europe/Rome' } }],
  'allday@google.com': [{ id: 'd1', iCalUID: 'allday@google.com',
    recurrence: ['RRULE:FREQ=WEEKLY'],
    start: { date: '2027-03-01' }, end: { date: '2027-03-02' } }],
  'single@google.com': [{ id: 's1', iCalUID: 'single@google.com',
    start: { dateTime: '2027-03-03T10:00:00Z' }, end: { dateTime: '2027-03-03T11:00:00Z' } }],
  'rdate@google.com': [{ id: 'r1', iCalUID: 'rdate@google.com',
    recurrence: ['RDATE:20270301T090000Z,20270305T090000Z'],
    start: { dateTime: '2027-03-01T09:00:00Z' }, end: { dateTime: '2027-03-01T10:00:00Z' } }]
};
var Calendar = { Events: {
  list: function (cal, a) { return { items: EVENTS[a.iCalUID] || [] }; },
  patch: function (res, cal, id) { calls.push(['patch', res, cal, id]); },
  remove: function (cal, id) { calls.push(['remove', cal, id]); }
} };
function w(p) { var n = calls.length; return [doGet({ parameter: p }).text, calls.slice(n)]; }
var C = 'me@example.com';
process.stdout.write(JSON.stringify({
  timedMid: w({ action: 'deleteevent', cal: C, uid: 'timed@google.com', orig: '2027-03-04T09:00:00Z', scope: 'following' }),
  timedFirst: w({ action: 'deleteevent', cal: C, uid: 'timed@google.com', orig: '2027-03-01T09:00:00Z', scope: 'following' }),
  replaceUntil: w({ action: 'deleteevent', cal: C, uid: 'until@google.com', orig: '2027-03-10T09:00:00Z', scope: 'following' }),
  allDayMid: w({ action: 'deleteevent', cal: C, uid: 'allday@google.com', orig: '2027-03-08', scope: 'following' }),
  allDayFirst: w({ action: 'deleteevent', cal: C, uid: 'allday@google.com', orig: '2027-03-01', scope: 'following' }),
  singleEv: w({ action: 'deleteevent', cal: C, uid: 'single@google.com', scope: 'following' }),
  rdateOnly: w({ action: 'deleteevent', cal: C, uid: 'rdate@google.com', orig: '2027-03-05T09:00:00Z', scope: 'following' }),
  missingOrig: w({ action: 'deleteevent', cal: C, uid: 'timed@google.com', scope: 'following' }),
  badOrig: w({ action: 'deleteevent', cal: C, uid: 'timed@google.com', orig: 'not-a-date', scope: 'following' })
}));
"""
    res = subprocess.run([node, '-'], input=harness, capture_output=True, encoding='utf-8')
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    C = 'me@example.com'
    assert out['timedMid'] == ['OK', [['patch', {
        'recurrence': ['RRULE:FREQ=DAILY;UNTIL=20270304T085959Z', 'EXDATE;TZID=Europe/Rome:20270302T100000']
    }, C, 't1']]], out['timedMid']
    assert out['timedFirst'] == ['OK', [['remove', C, 't1']]], out['timedFirst']
    assert out['replaceUntil'] == ['OK', [['patch', {
        'recurrence': ['RRULE:FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20270310T085959Z']
    }, C, 'u1']]], out['replaceUntil']
    assert out['allDayMid'] == ['OK', [['patch', {
        'recurrence': ['RRULE:FREQ=WEEKLY;UNTIL=20270307']
    }, C, 'd1']]], out['allDayMid']
    assert out['allDayFirst'] == ['OK', [['remove', C, 'd1']]], out['allDayFirst']
    assert out['singleEv'] == ['OK', [['remove', C, 's1']]], out['singleEv']
    assert out['rdateOnly'] == ['ERROR change it in Google Calendar', []], out['rdateOnly']
    assert out['missingOrig'] == ['ERROR missing orig', []], out['missingOrig']
    assert out['badOrig'] == ['ERROR bad time', []], out['badOrig']


def test_google_script_v6_edit_following_rrule_and_multical_colors():
    node = shutil.which('node')
    if not node:
        print('      (skipped: node not installed)')
        return
    import json
    import subprocess
    script = open(os.path.join(ROOT, 'tools', 'GoogleTasksFeed.gs'), encoding='utf-8').read()
    harness = script + r"""
var calls = [], failPatch = false;
var PropertiesService = { getScriptProperties: function () { return { getProperty: function () { return null; } }; } };
var ContentService = { MimeType: { ICAL: 'ical' }, createTextOutput: function (s) {
  return { text: s, setMimeType: function () { return this; } }; } };
var Utilities = { formatDate: function () { return '20270303T080000Z'; } };
var Tasks = {
  Tasklists: { list: function () { return { items: [] }; }, get: function () { return { id: 'L1' }; } },
  Tasks: { list: function () { return { items: [] }; } }
};
var EVENTS = {
  'timed@google.com': [{ id: 't1', iCalUID: 'timed@google.com', summary: 'Analisi 1', location: 'T.2.3', colorId: '7',
    recurrence: ['RRULE:FREQ=WEEKLY;BYDAY=MO,WE'],
    start: { dateTime: '2027-03-01T10:00:00+01:00', timeZone: 'Europe/Rome' },
    end: { dateTime: '2027-03-01T12:00:00+01:00', timeZone: 'Europe/Rome' } }],
  'cnt@google.com': [{ id: 'c1', iCalUID: 'cnt@google.com', summary: 'Corso',
    recurrence: ['RRULE:FREQ=DAILY;COUNT=5'],
    start: { dateTime: '2027-03-01T09:00:00Z', timeZone: 'Europe/Rome' },
    end: { dateTime: '2027-03-01T10:00:00Z', timeZone: 'Europe/Rome' } }],
  'day@google.com': [{ id: 'd1', iCalUID: 'day@google.com', summary: 'Turni',
    recurrence: ['RRULE:FREQ=WEEKLY'],
    start: { date: '2027-03-01' }, end: { date: '2027-03-02' } }]
};
var CAL_EVENTS = {
  'primary': [{ id: 'e1', iCalUID: 'p1@google.com', colorId: '11', status: 'confirmed' }],
  'uni@group.calendar.google.com': [
    { id: 'e2', iCalUID: 'u1@google.com', colorId: '3', status: 'confirmed' },
    { id: 'e1dup', iCalUID: 'p1@google.com', colorId: '11', status: 'confirmed' }
  ]
};
var Calendar = {
  Calendars: { get: function () { return { timeZone: 'Europe/Rome' }; } },
  CalendarList: { list: function () {
    return { items: [
      { id: 'me@example.com', primary: true },
      { id: 'uni@group.calendar.google.com' },
      { id: 'it.italian#holiday@group.v.calendar.google.com' },
      { id: 'addressbook#contacts@group.v.calendar.google.com' }
    ] };
  } },
  Events: {
    list: function (cal, a) {
      if (a.iCalUID) return { items: EVENTS[a.iCalUID] || [] };
      calls.push(['evlist', cal]);
      return { items: CAL_EVENTS[cal] || [] };
    },
    instances: function (cal, id, a) {
      if (id === 'c1') return { items: [{ id: 'i1' }, { id: 'i2' }] };
      return { items: [] };
    },
    insert: function (res, cal) { calls.push(['insert', res, cal]); return { id: 'newId', iCalUID: 'split1@google.com' }; },
    patch: function (res, cal, id) {
      if (failPatch) throw new Error('Patch failed');
      calls.push(['patch', res, cal, id]);
    },
    move: function (cal, id, dest) { calls.push(['move', cal, id, dest]); },
    remove: function (cal, id) { calls.push(['remove', cal, id]); }
  }
};
function w(p) { var n = calls.length; return [doGet({ parameter: p }).text, calls.slice(n)]; }
var C = 'me@example.com';
var feedCallsStart = calls.length;
var feed = buildFeed();
var feedCalls = calls.slice(feedCallsStart);
var out = {
  feed: feed,
  feedCalls: feedCalls,
  splitMid: w({ action: 'editevent', cal: C, uid: 'timed@google.com', orig: '2027-03-08T09:00:00Z', scope: 'following',
                title: 'Analisi 1 (Lab)', location: 'T.1.1',
                start: '2027-03-08T10:00:00Z', end: '2027-03-08T12:00:00Z' }),
  splitMoveCal: w({ action: 'editevent', cal: C, uid: 'timed@google.com', orig: '2027-03-08T09:00:00Z', scope: 'following',
                    tocal: 'uni@group.calendar.google.com', rrule: 'FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,FR;UNTIL=20270630' }),
  splitCount: w({ action: 'editevent', cal: C, uid: 'cnt@google.com', orig: '2027-03-03T09:00:00Z', scope: 'following',
                  title: 'Corso 2' }),
  splitFirst: w({ action: 'editevent', cal: C, uid: 'timed@google.com', orig: '2027-03-01T09:00:00Z', scope: 'following',
                  title: 'Analisi Nuova', start: '2027-03-02T10:00:00Z', end: '2027-03-02T12:00:00Z' }),
  splitNoRep: w({ action: 'editevent', cal: C, uid: 'day@google.com', orig: '2027-03-08', scope: 'following',
                  rrule: '', date: '2027-03-09', days: '1' }),
  createCustomTimed: w({ action: 'createevent', cal: C, title: 'Lez',
                         start: '2027-03-01T09:00:00Z', end: '2027-03-01T11:00:00Z',
                         rrule: 'FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE,FR;UNTIL=20270630' }),
  createCustomAllDay: w({ action: 'createevent', cal: C, title: 'Turno',
                          date: '2027-03-01', days: '1',
                          rrule: 'FREQ=WEEKLY;INTERVAL=1;BYDAY=MO,TH;UNTIL=20270630T235959Z' }),
  badInterval: w({ action: 'createevent', cal: C, title: 'X',
                   start: '2027-03-01T09:00:00Z', end: '2027-03-01T10:00:00Z',
                   rrule: 'FREQ=WEEKLY;INTERVAL=0' })
};
failPatch = true;
out.splitRollback = w({ action: 'editevent', cal: C, uid: 'timed@google.com', orig: '2027-03-08T09:00:00Z',
                        scope: 'following', title: 'Rollback' });
process.stdout.write(JSON.stringify(out));
"""
    res = subprocess.run([node, '-'], input=harness, capture_output=True, encoding='utf-8')
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    C = 'me@example.com'
    # Multi-calendar per-event colors + version 6
    assert 'X-WC-VERSION:6\r\n' in out['feed']
    assert out['feedCalls'] == [['evlist', 'primary'], ['evlist', 'uni@group.calendar.google.com']], out['feedCalls']
    assert out['feed'].count('X-WC-ECOLOR;UID=p1@google.com:11\r\n') == 1, out['feed']
    assert 'X-WC-ECOLOR;UID=u1@google.com:3\r\n' in out['feed'], out['feed']
    # Split mid-series: inserts new series + truncates old series with UNTIL
    assert out['splitMid'][0] == 'OK split1@google.com', out['splitMid']
    assert out['splitMid'][1][0] == ['insert', {
        'summary': 'Analisi 1 (Lab)', 'location': 'T.1.1', 'colorId': '7',
        'start': {'dateTime': '2027-03-08T10:00:00Z', 'timeZone': 'Europe/Rome'},
        'end': {'dateTime': '2027-03-08T12:00:00Z', 'timeZone': 'Europe/Rome'},
        'recurrence': ['RRULE:FREQ=WEEKLY;BYDAY=MO,WE']
    }, C], out['splitMid']
    assert out['splitMid'][1][1] == ['patch', {'recurrence': ['RRULE:FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20270308T085959Z']}, C, 't1']
    # Split moving to another calendar + custom RRULE (UNTIL normalized to UTC datetime for timed)
    assert out['splitMoveCal'][0] == 'OK split1@google.com'
    assert out['splitMoveCal'][1][0][2] == 'uni@group.calendar.google.com'
    assert out['splitMoveCal'][1][0][1]['recurrence'] == ['RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,FR;UNTIL=20270630T235959Z']
    assert out['splitMoveCal'][1][1] == ['patch', {'recurrence': ['RRULE:FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20270308T085959Z']}, C, 't1']
    # Split COUNT=5 with 2 past instances -> remaining COUNT=3
    assert out['splitCount'][0] == 'OK split1@google.com'
    assert out['splitCount'][1][0][1]['recurrence'] == ['RRULE:FREQ=DAILY;COUNT=3'], out['splitCount']
    # First occurrence edited in place (no split, keeps timezone)
    assert out['splitFirst'][0] == 'OK', out['splitFirst']
    assert out['splitFirst'][1] == [['patch', {
        'summary': 'Analisi Nuova',
        'start': {'dateTime': '2027-03-02T10:00:00Z', 'timeZone': 'Europe/Rome'},
        'end': {'dateTime': '2027-03-02T12:00:00Z', 'timeZone': 'Europe/Rome'}
    }, C, 't1']], out['splitFirst']
    # Split with rrule='' -> single all-day event + old series truncated to previous day
    assert out['splitNoRep'][0] == 'OK split1@google.com', out['splitNoRep']
    assert 'recurrence' not in out['splitNoRep'][1][0][1]
    assert out['splitNoRep'][1][1] == ['patch', {'recurrence': ['RRULE:FREQ=WEEKLY;UNTIL=20270307']}, C, 'd1']
    # Custom RRULE normalization on create
    assert out['createCustomTimed'][0] == 'OK split1@google.com'
    assert out['createCustomTimed'][1][0][1]['recurrence'] == ['RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE,FR;UNTIL=20270630T235959Z']
    assert out['createCustomAllDay'][1][0][1]['recurrence'] == ['RRULE:FREQ=WEEKLY;BYDAY=MO,TH;UNTIL=20270630']
    assert out['badInterval'] == ['ERROR bad repeat', []]
    # Patch failure rolls back inserted split event
    assert out['splitRollback'][0] == 'ERROR Patch failed'
    assert out['splitRollback'][1][-1] == ['remove', C, 'newId'], out['splitRollback']


def test_edit_recurring_following_events():
    v6_ics = open(os.path.join(FIXTURES, 'tasks_v3.ics'), encoding='utf-8').read().replace('X-WC-VERSION:3', 'X-WC-VERSION:6')
    unbounded_ics = EDIT_ICS.replace('RRULE:FREQ=DAILY;COUNT=5', 'RRULE:FREQ=DAILY')
    # Check EN and IT edit-confirm layout bounds and zero overlap
    for lang, labels in (
        ('en', ('This event', 'This and following events', 'All events', 'Cancel')),
        ('it', ('Questo evento', 'Questo e i successivi', 'Tutti gli eventi', 'Annulla')),
    ):
        sk = edit_skin(Language=lang, TasksToken='t')
        try:
            m, g = sk.mock, sk.g
            open(os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics'), 'w', encoding='utf-8', newline='').write(v6_ics)
            g.Reload(3)
            open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[2])
            g.ItemEdit()
            m.vars['CreateTitle'] = 'Daily New'
            g.CreateSubmit()
            texts = card_texts(sk)
            for lbl in labels:
                assert lbl in texts, (lang, lbl, texts)
            card_x, card_y = float(m.opt('CrCard', 'X')) + 12, float(m.opt('CrCard', 'Y')) + 12
            card_w, card_h = float(m.opt('CrCard', 'W')) - 24, float(m.opt('CrCard', 'H')) - 24
            boxes = []
            for lbl in labels:
                meter = card_el(sk, lbl)
                cx, cy = float(m.opt(meter, 'X')), float(m.opt(meter, 'Y'))
                w, h = float(m.opt(meter, 'W')), float(m.opt(meter, 'H'))
                x0, x1, y0, y1 = cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2
                assert x0 >= card_x and x1 <= card_x + card_w and y0 >= card_y and y1 <= card_y + card_h
                boxes.append((lbl, x0, y0, x1, y1))
            for i, (la, ax0, ay0, ax1, ay1) in enumerate(boxes):
                for lb, bx0, by0, bx1, by1 in boxes[i + 1:]:
                    assert not (ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1), (lang, la, lb)
            g.CardClose()
            sk.check_clean()
        finally:
            sk.close()

    # End-to-end split edit: local preview across weeks, reconciliation, and error rollback
    sk = edit_skin(TasksToken='t')
    try:
        m, g = sk.mock, sk.g
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(unbounded_ics)
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics'), 'w', encoding='utf-8', newline='').write(v6_ics)
        g.Reload(1)
        g.Reload(3)
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[2])
        g.ItemEdit()
        m.vars['CreateTitle'] = 'Analisi Nuova'
        g.CreateSubmit()
        run_action(sk, m.opt(card_el(sk, 'This and following events'), 'LeftMouseUpAction'))
        assert sorted(event_meters(sk, 'Daily')) == [0, 1]
        assert sorted(event_meters(sk, 'Analisi Nuova')) == [2, 3, 4, 5, 6]
        url = task_params(sk)[-1]
        assert 'action=editevent' in url and 'scope=following' in url and 'title=Analisi%20Nuova' in url, url
        m.measure_values['MeasureTaskAction'] = 'OK split1@google.com'
        g.TaskResult()
        # Next week shows the new title
        g.ShiftWeek(1)
        assert sorted(event_meters(sk, 'Analisi Nuova')) == [0, 1, 2, 3, 4, 5, 6]
        assert event_meters(sk, 'Daily') == {}
        g.ShiftWeek(-1)
        # Updated feed reconciles and drops local override cleanly
        split_ics = unbounded_ics.replace('RRULE:FREQ=DAILY', 'RRULE:FREQ=DAILY;UNTIL=20270303T085959Z').replace(
            'END:VCALENDAR\r\n',
            'BEGIN:VEVENT\r\nUID:split1@google.com\r\nDTSTART:20270303T090000Z\r\nDTEND:20270303T093000Z\r\n'
            'RRULE:FREQ=DAILY\r\nSUMMARY:Analisi Nuova\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n'
        )
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(split_ics)
        g.Reload(1)
        assert sorted(event_meters(sk, 'Daily')) == [0, 1]
        assert sorted(event_meters(sk, 'Analisi Nuova')) == [2, 3, 4, 5, 6]
        assert g._WC.edit.changes['1\x01rec@google.com\x01>'] is None
        # Error rollback on following edit
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Analisi Nuova')[3])
        g.ItemEdit()
        g.CreateInputClosed()
        g.CreateAdjust('date', 1)  # moving date still allows following on v6
        g.CardTitle()
        m.vars['CreateTitle'] = 'WillFail'
        g.CreateSubmit()
        assert 'This and following events' in card_texts(sk) and 'All events' not in card_texts(sk)
        g.ItemSave('following')
        assert event_meters(sk, 'WillFail')
        m.measure_values['MeasureTaskAction'] = 'ERROR Refused'
        g.TaskResult()
        assert not event_meters(sk, 'WillFail') and sorted(event_meters(sk, 'Analisi Nuova')) == [2, 3, 4, 5, 6]
        sk.check_clean()
    finally:
        sk.close()


def test_custom_recurrence_picker():
    v5_ics = open(os.path.join(FIXTURES, 'tasks_v3.ics'), encoding='utf-8').read().replace('X-WC-VERSION:3', 'X-WC-VERSION:5')
    v6_ics = open(os.path.join(FIXTURES, 'tasks_v3.ics'), encoding='utf-8').read().replace('X-WC-VERSION:3', 'X-WC-VERSION:6')
    # v5 does not show Custom...
    sk = edit_skin(TasksToken='t')
    try:
        m, g = sk.mock, sk.g
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics'), 'w', encoding='utf-8', newline='').write(v5_ics)
        g.Reload(3)
        g.CreateNew()
        g.CardMenu('repeat')
        assert 'Custom...' not in card_texts(sk)
        g.CardClose()
        sk.check_clean()
    finally:
        sk.close()

    # v6 custom repeat builder: interval=2, Mon/Wed/Fri, until 30/06/2027 (typed)
    sk = edit_skin(TasksToken='t')
    try:
        m, g = sk.mock, sk.g
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar3.ics'), 'w', encoding='utf-8', newline='').write(v6_ics)
        g.Reload(3)
        g.CreateNew()
        # Wheel cycling skips CUSTOM
        for _ in range(10):
            g.CardCycle('repeat', 1)
        assert g._WC.edit.card.rrule != 'CUSTOM'
        g.CardMenu('repeat')
        g.CreateInputClosed()
        texts = card_texts(sk)
        assert 'Custom...' in texts, texts
        run_action(sk, m.opt(card_el(sk, 'Custom...'), 'LeftMouseUpAction'))
        assert 'Custom repeat' in card_texts(sk)
        g.RecurPickFreq('WEEKLY')
        g.RecurPickInterval(1)  # 1 -> 2
        g.RecurPickDay(1)       # add Mon (Wed=3 already selected)
        g.RecurPickDay(5)       # add Fri
        g.RecurPickEnd('date')
        g.RecurPickUntilType()
        m.vars['CreateTime'] = '30/06/2027'
        g.TimeSubmit()
        assert g._WC.edit.card.menu is not None and g._WC.edit.card.menu.kind == 'recur'
        rtexts = card_texts(sk)
        assert any('30 Jun 2027' in t for t in rtexts), rtexts
        assert any('Every 2 weeks' in t and '30 Jun' in t for t in rtexts), rtexts
        g.RecurPickApply()
        assert g._WC.edit.card.rrule == 'FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE,FR;UNTIL=20270630'
        m.vars['CreateTitle'] = 'Corso Bisettimanale'
        g.CreateSubmit()
        url = task_params(sk)[-1]
        assert 'rrule=FREQ%3DWEEKLY%3BINTERVAL%3D2%3BBYDAY%3DMO%2CWE%2CFR%3BUNTIL%3D20270630' in url, url
        assert sorted(event_meters(sk, 'Corso Bisettimanale')) == [2, 4]
        sk.check_clean()
    finally:
        sk.close()


def test_next_event_pill_and_reminders():
    # Event Lezione is at 10:00 UTC -> pick local time 12 min before it
    s0 = clock_of(utc(2027, 3, 3, 10))
    lh = int(s0[:2])
    sk = edit_skin(ShowNextEvent='1', NextEventMinutes='60', ReminderMinutes='15')
    try:
        m, g = sk.mock, sk.g
        ics_loc = EDIT_ICS.replace('SUMMARY:Lezione\r\n', 'SUMMARY:Lezione\r\nLOCATION:T.2.3\r\n')
        open(os.path.join(sk.dir, 'DownloadFile', 'calendar1.ics'), 'w', encoding='utf-8', newline='').write(ics_loc)
        g.Reload(1)
        zdir = os.path.join(sk.dir, '@Resources', 'ZOrder')
        os.makedirs(zdir, exist_ok=True)
        notify_path = os.path.join(zdir, 'Notify.txt')
        # Set clock to 12 minutes before Lezione (lh-1:48)
        sk.at(2027, 3, 3, lh - 1, 48, 0)
        g.Update()
        assert m.shown('TbNextBg') and m.shown('TbNext')
        assert m.opt('TbNext', 'Text') == 'In 12m \u00b7 Lezione', m.opt('TbNext', 'Text')
        assert 'Lezione' in sk.tip('TbNextBg') and 'T.2.3' in sk.tip('TbNextBg')
        # Notify.txt was written with title, body, and Meet link
        assert os.path.exists(notify_path)
        nlines = open(notify_path, encoding='utf-8').read().splitlines()
        assert nlines[0] == 'In 12 min \u00b7 Lezione', nlines
        assert 'T.2.3' in nlines[1] and nlines[2] == 'https://meet.google.com/abc-defg-hij', nlines
        # Delete Notify.txt (as ZOrderHelper does) and advance 1 min: must NOT re-notify same occurrence
        os.remove(notify_path)
        sk.at(2027, 3, 3, lh - 1, 49, 0)
        g.Update()
        assert not os.path.exists(notify_path)
        assert m.opt('TbNext', 'Text') == 'In 11m \u00b7 Lezione'
        # Left click opens Lezione details card; middle click opens Meet link
        g.NextEventOpen()
        assert m.shown('CrCard') and 'Lezione' in card_texts(sk)
        g.CardClose()
        m.bangs.clear()
        g.NextEventLink()
        assert any('https://meet.google.com/abc-defg-hij' in str(b) for b in m.bangs), m.bangs
        # Toggle ShowNextEvent off live from Settings panel
        g.Settings()
        g.SettingsToggle('ShowNextEvent')
        assert not m.shown('TbNextBg') and not m.shown('TbNext')
        g.CardClose()
        assert m.shown('TbNextBg')  # cancel restores live preview
        sk.check_clean()
    finally:
        sk.close()


def test_calendar_filter_shortcuts_and_cleanups():
    # 1 calendar: BtnCalFilter hidden; findHint EN has 'March 2027' (not 'marzo 2027')
    sk1 = Skin()
    try:
        sk1.start(2027, 3, 3, 12)
        assert not sk1.mock.shown('BtnCalFilter')
        hint = sk1.g._WC.LANGS.en.card.findHint
        assert 'March 2027' in hint and 'marzo' not in hint, hint
        sk1.check_clean()
    finally:
        sk1.close()

    # 3 calendars: BtnCalFilter shown, toggles feeds live, updates overdue & Keys.txt & CardBackOrClose
    sk = edit_skin(IcalUrl2=HOLIDAY_URL)
    try:
        m, g = sk.mock, sk.g
        zdir = os.path.join(sk.dir, '@Resources', 'ZOrder')
        os.makedirs(zdir, exist_ok=True)
        keys_path = os.path.join(zdir, 'Keys.txt')
        shutil.copy(os.path.join(FIXTURES, 'holidays.ics'), os.path.join(sk.dir, 'DownloadFile', 'calendar2.ics'))
        g.Reload(2)
        g.Initialize()
        assert os.path.exists(keys_path) and open(keys_path, encoding='utf-8').read().strip().endswith('open')
        assert m.shown('BtnCalFilter')
        assert int(m.opt('BtnCalFilter', 'X')) + 32 < int(m.opt('BtnSearch', 'X'))
        assert event_meters(sk, 'Lezione') and 'Festa di prova' in sk.all_day()
        # Open filter popover: Keys.txt switches to 'card'
        g.CalFilterOpen()
        assert m.shown('CrCard') and 'Calendars' in card_texts(sk)
        assert open(keys_path, encoding='utf-8').read().strip().endswith('card')
        # Hide feed 1: Lezione disappears, holiday and task stay, Show all appears
        g.CalFilterToggle(1)
        assert not event_meters(sk, 'Lezione') and 'Festa di prova' in sk.all_day()
        assert 'Show all' in card_texts(sk)
        # Close card via Esc (CardBackOrClose), verify BtnCalFilter active tooltip
        g.CardBackOrClose()
        assert not m.shown('CrCard')
        assert open(keys_path, encoding='utf-8').read().strip().endswith('open')
        assert 'Hidden:' in sk.tip('BtnCalFilter')
        # Re-open filter popover and Show all restores feed 1
        g.CalFilterOpen()
        g.CalFilterShowAll()
        assert event_meters(sk, 'Lezione') and 'Show all' not in card_texts(sk)
        g.CardBackOrClose()
        assert not m.shown('CrCard')
        open_card(sk, 'EvBg%d' % event_meters(sk, 'Daily')[2])
        g.ItemDeleteAsk(1)
        assert 'Delete recurring event:' in card_texts(sk)
        g.CardBackOrClose()
        assert m.shown('CrCard') and 'Edit' in card_texts(sk)
        g.CardBackOrClose()
        assert not m.shown('CrCard')
        # Minimize removes Keys.txt; MiniRestore recreates it
        g.Minimize()
        assert not os.path.exists(keys_path)
        g.MiniRestore()
        assert os.path.exists(keys_path) and open(keys_path, encoding='utf-8').read().strip().endswith('open')
        sk.check_clean()
    finally:
        sk.close()


def main():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_') and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print('ok    ' + name)
        except Exception:
            failed += 1
            print('FAIL  ' + name)
            traceback.print_exc()
    print('\n%d passed, %d failed' % (len(tests) - failed, failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
