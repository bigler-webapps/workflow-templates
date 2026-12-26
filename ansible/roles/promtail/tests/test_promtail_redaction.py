"""WM-SEC-7 — guard Promtail's Docker log redaction pipeline."""

import re
from pathlib import Path

import pytest
import yaml
from jinja2 import Environment

ROLE = Path(__file__).resolve().parents[1]
TEMPLATE = ROLE / "templates" / "promtail-config.yml.j2"


@pytest.fixture(params=[False, True], ids=["keep-debug", "drop-debug"])
def rendered_config(request):
    source = TEMPLATE.read_text(encoding="utf-8")
    rendered = Environment().from_string(source).render(
        promtail_loki_url="http://127.0.0.1:3100/loki/api/v1/push",
        inventory_hostname="staging",
        promtail_drop_debug=request.param,
        promtail_redact_secrets=True,
    )
    return request.param, yaml.safe_load(rendered)


def _docker_stages(config):
    jobs = config["scrape_configs"]
    docker = next(job for job in jobs if job["job_name"] == "docker")
    return docker["pipeline_stages"]


def _apply_replace_stages(line, stages):
    for stage in stages:
        if "replace" not in stage:
            continue
        spec = stage["replace"]
        expression = spec["expression"]
        assert not re.search(r"\(\?[=!<]|\\[1-9]", expression), expression
        regex = re.compile(expression)

        def replace_capture(match, spec=spec):
            # Like Promtail: only the capture groups are replaced, the rest of the match stays.
            out, pos = [], match.start()
            for index in range(1, regex.groups + 1):
                start, end = match.span(index)
                if start < 0:
                    continue
                out.append(match.string[pos:start] + spec["replace"])
                pos = end
            out.append(match.string[pos:match.end()])
            return "".join(out)

        line = regex.sub(replace_capture, line)
    return line


BUILTIN_CASES = [
        ('{"RequestPath":"/reset/UID123/TOKEN456/","Status":200}', '{"RequestPath":"/reset/<redacted>/<redacted>/","Status":200}'),
        ('GET /invite/USER7/INVITE8/ HTTP/1.1', 'GET /invite/<redacted>/<redacted>/ HTTP/1.1'),
        ('GET /api/users/password-reset/USER9/RESET10/ HTTP/1.1', 'GET /api/users/password-reset/<redacted>/<redacted>/ HTTP/1.1'),
        ('GET /photo/42/?k=GALLERYKEY HTTP/1.1', 'GET /photo/42/?k=<redacted> HTTP/1.1'),
        ('GET /api/v1/webhooks/kuma/KUMASECRET/ HTTP/1.1', 'GET /api/v1/webhooks/kuma/<redacted>/ HTTP/1.1'),
        ('{"RequestURI":"/photo/?a=1\\u0026k=JSONKEY\\u0026b=2"}', '{"RequestURI":"/photo/?a=1\\u0026k=<redacted>\\u0026b=2"}'),
        ('GET /reset/U1/T1/?k=K1 /invite/U2/T2/ HTTP/1.1', 'GET /reset/<redacted>/<redacted>/?k=<redacted> /invite/<redacted>/<redacted>/ HTTP/1.1'),
        ('GET /api/users/me/ /api/healthz /reset-password-help/?page=2&sort=k_name HTTP/1.1', 'GET /api/users/me/ /api/healthz /reset-password-help/?page=2&sort=k_name HTTP/1.1'),
        ('application log mentions invite but has no credential path', 'application log mentions invite but has no credential path'),
        ('GET /photo/?mk=KEEP&kk=ALSOKEEP HTTP/1.1', 'GET /photo/?mk=KEEP&kk=ALSOKEEP HTTP/1.1'),
        ('GET /photo/?page=2&k=GALLERYKEY HTTP/1.1', 'GET /photo/?page=2&k=<redacted> HTTP/1.1'),
        ('GET /photo/?k=FIRST&page=2&k=SECOND HTTP/1.1', 'GET /photo/?k=<redacted>&page=2&k=<redacted> HTTP/1.1'),
]


@pytest.mark.parametrize(("line", "expected"), BUILTIN_CASES)
def test_docker_redaction_replaces_only_secret_values(rendered_config, line, expected):
    _, config = rendered_config
    stages = _docker_stages(config)
    assert _apply_replace_stages(line, stages) == expected


def test_redaction_precedes_optional_debug_drop_and_auth_job_is_untouched(rendered_config):
    drop_debug, config = rendered_config
    stages = _docker_stages(config)
    replace_indexes = [i for i, stage in enumerate(stages) if "replace" in stage]
    assert len(replace_indexes) == 4
    assert replace_indexes == list(range(4))
    drop_indexes = [i for i, stage in enumerate(stages) if "drop" in stage]
    assert bool(drop_indexes) is drop_debug
    if drop_indexes:
        assert drop_indexes[0] > replace_indexes[-1]
        assert stages[drop_indexes[0]]["drop"]["expression"] == r"(?i)level=debug|\blevel\s*:\s*debug\b"

    auth = next(job for job in config["scrape_configs"] if job["job_name"] == "auth_log")
    assert "pipeline_stages" not in auth


@pytest.mark.parametrize("drop_debug", [False, True], ids=["keep-debug", "drop-debug"])
def test_redaction_toggle_can_disable_replace_stages(drop_debug):
    rendered = Environment().from_string(TEMPLATE.read_text(encoding="utf-8")).render(
        promtail_loki_url="http://127.0.0.1:3100/loki/api/v1/push",
        inventory_hostname="staging",
        promtail_drop_debug=drop_debug,
        promtail_redact_secrets=False,
    )
    config = yaml.safe_load(rendered)
    stages = _docker_stages(config)
    assert not any("replace" in stage for stage in stages)
    # The pre-existing debug drop is independent of the redaction toggle.
    assert any("drop" in stage for stage in stages) is drop_debug


_VARS = dict(
    promtail_loki_url="http://127.0.0.1:3100/loki/api/v1/push",
    inventory_hostname="staging",
    promtail_drop_debug=True,
    promtail_redact_secrets=True,
    promtail_redact_extra_expressions=[],
    promtail_config_dir="/srv/promtail/config",
    promtail_version="3.3.2",
)


def _render_compose(**overrides):
    """Render docker-compose.yml.j2 with `lookup('template', ...)` and `hash` emulated as Ansible provides them."""
    import hashlib

    from jinja2 import FileSystemLoader

    variables = {**_VARS, **overrides}
    env = Environment(loader=FileSystemLoader(str(ROLE / "templates")))
    env.globals["lookup"] = lambda _plugin, name: env.get_template(name).render(**variables)
    env.filters["hash"] = lambda value, algo: hashlib.new(algo, value.encode("utf-8")).hexdigest()
    return yaml.safe_load(env.get_template("docker-compose.yml.j2").render(**variables))


def test_config_change_changes_the_compose_so_up_recreates_the_container():
    """The config is an atomically replaced bind mount; only a compose change recreates a running Promtail."""
    labels = _render_compose()["services"]["promtail"]["labels"]
    sha_on = labels["com.biglerconsult.promtail.config-sha256"]
    assert len(sha_on) == 64
    sha_off = _render_compose(promtail_redact_secrets=False)["services"]["promtail"]["labels"][
        "com.biglerconsult.promtail.config-sha256"]
    assert sha_on != sha_off
    assert sha_on == _render_compose()["services"]["promtail"]["labels"]["com.biglerconsult.promtail.config-sha256"]
    # The label is the sha256 of the REAL rendered config, so any config value change moves it.
    import hashlib

    rendered = Environment().from_string(TEMPLATE.read_text(encoding="utf-8")).render(**_VARS)
    assert sha_on == hashlib.sha256(rendered.encode("utf-8")).hexdigest()
    other_host = _render_compose(inventory_hostname="other")["services"]["promtail"]["labels"][
        "com.biglerconsult.promtail.config-sha256"]
    assert other_host != sha_on


# --- WM-SEC-78: extra redaction list (`promtail_redact_extra_expressions`) ---------------------------------------

# The test's own copy of the example expressions (RE2); values in the sample lines are invented.
EXTRA = [
    r'(?:[?&]|\\u0026)(?:token|rt|invite)=([^\\&\s"]+)',
    r'/(?:sign|invitations?|signature-requests|story|story-media|orders/status|shop/order|feedback|public/polls|gk)/([^/?\s"\\]+)',
    r'/calendar/([^/?\s"\\]+?)\.ics',
    r'/(?:offers/public|offerte)/([^?\s"\\]+?)(?:/(?:accept|decline|change-request|renewal))?/?(?:[?\s"\\]|$)',
    r'/join/[^/?\s"\\]+/([^/?\s"\\]+)',
    r'/(?:r|t)/([^/?\s"\\]{20,})',
]

BUILTIN_EXPRESSIONS = [
    r'(?:/(?:reset|invite|password-reset)/)([^/?\s"\\]+)',
    r'(?:/(?:reset|invite|password-reset)/[^/?\s"\\]+/)([^/?\s"\\]+)',
    r'(?:[?&]|\\u0026)k=([^\\&\s"]+)',
    r'(?:/webhooks/kuma/)([^/?\s"\\]+)',
]

R = "<redacted>"
LONG = "SHORTLINKtoken0123456789"  # 24 characters

PATH_PREFIXES = [
    "sign", "invitations", "invitation", "signature-requests", "story", "story-media",
    "orders/status", "shop/order", "feedback", "public/polls", "gk",
]


def _stages(extra=EXTRA, redact=True, drop=True):
    rendered = Environment().from_string(TEMPLATE.read_text(encoding="utf-8")).render(
        **{**_VARS, "promtail_redact_extra_expressions": extra,
           "promtail_redact_secrets": redact, "promtail_drop_debug": drop})
    return _docker_stages(yaml.safe_load(rendered))


def _redact(line, extra=EXTRA):
    return _apply_replace_stages(line, _stages(extra))


def _secret_cases():
    cases = [
        # query shape
        ("GET /x/?a=1&token=TOK%3D12:ab&b=2 HTTP/1.1", f"GET /x/?a=1&token={R}&b=2 HTTP/1.1"),
        ("GET /x/?rt=RT%2F9:z HTTP/1.1", f"GET /x/?rt={R} HTTP/1.1"),
        ("GET /x/?invite=INV1 HTTP/1.1", f"GET /x/?invite={R} HTTP/1.1"),
        ('{"RequestURI":"/x/?a=1\\u0026rt=RT%2F9:z\\u0026b=2"}', f'{{"RequestURI":"/x/?a=1\\u0026rt={R}\\u0026b=2"}}'),
        ('{"RequestURI":"/x/?token=T%3A1\\u0026invite=I2"}', f'{{"RequestURI":"/x/?token={R}\\u0026invite={R}"}}'),
        # calendar
        ("GET /calendar/CAL%3A1.ics HTTP/1.1", f"GET /calendar/{R}.ics HTTP/1.1"),
        ('{"RequestURI":"/calendar/CAL1.ics?a=1\\u0026b=2"}', f'{{"RequestURI":"/calendar/{R}.ics?a=1\\u0026b=2"}}'),
        # offers, bare route end
        ("GET /offers/public/OFFTOK:9/accept", f"GET /offers/public/{R}/accept"),
        # join: the project stays readable
        ("GET /join/my-project/JOIN%3A1 HTTP/1.1", f"GET /join/my-project/{R} HTTP/1.1"),
        ('{"RequestURI":"/join/my-project/JOIN%3A1\\u0026a=1"}', f'{{"RequestURI":"/join/my-project/{R}\\u0026a=1"}}'),
    ]
    for prefix in PATH_PREFIXES:  # one-segment path shapes
        cases += [
            (f"GET /{prefix}/VALUE%2F1:2 HTTP/1.1", f"GET /{prefix}/{R} HTTP/1.1"),
            (f"GET /{prefix}/VALUE%2F1:2/?a=1 HTTP/1.1", f"GET /{prefix}/{R}/?a=1 HTTP/1.1"),
            (f'{{"RequestURI":"/{prefix}/VALUE%2F1:2\\u0026n=1"}}', f'{{"RequestURI":"/{prefix}/{R}\\u0026n=1"}}'),
        ]
    # offers: the token may contain / and :, the route stays readable
    for route in ("", "/accept", "/decline", "/change-request", "/renewal", "/accept/"):
        cases += [
            (f"GET /offers/public/OFF/ER:1%2F2{route} HTTP/1.1", f"GET /offers/public/{R}{route} HTTP/1.1"),
            (f"GET /offers/public/OFF/ER:1%2F2{route}?a=1 HTTP/1.1", f"GET /offers/public/{R}{route}?a=1 HTTP/1.1"),
            (f'{{"RequestURI":"/offers/public/OFF/ER:1%2F2{route}\\u0026x=1"}}',
             f'{{"RequestURI":"/offers/public/{R}{route}\\u0026x=1"}}'),
            (f'{{"RequestURI":"/offers/public/OFF/ER:1%2F2{route}"}}', f'{{"RequestURI":"/offers/public/{R}{route}"}}'),
        ]
    # the mailed offer link of the page itself
    cases += [
        ("GET /offerte/OFF/ER:1%2F2 HTTP/1.1", f"GET /offerte/{R} HTTP/1.1"),
        ('{"RequestURI":"/offerte/OFF:1\\u0026x=1"}', f'{{"RequestURI":"/offerte/{R}\\u0026x=1"}}'),
    ]
    for letter in ("r", "t"):  # short links, also behind a site name
        cases += [
            (f"GET /{letter}/{LONG} HTTP/1.1", f"GET /{letter}/{R} HTTP/1.1"),
            (f"GET https://site.example/{letter}/{LONG}?a=1 HTTP/1.1", f"GET https://site.example/{letter}/{R}?a=1 HTTP/1.1"),
            (f"GET /site-x/{letter}/{LONG} HTTP/1.1", f"GET /site-x/{letter}/{R} HTTP/1.1"),
            (f'{{"RequestURI":"/{letter}/{LONG}\\u0026a=1"}}', f'{{"RequestURI":"/{letter}/{R}\\u0026a=1"}}'),
        ]
    return cases


@pytest.mark.parametrize(("line", "expected"), _secret_cases())
def test_extra_expressions_lose_only_the_secret_part(line, expected):
    assert _redact(line) == expected


UNCHANGED = [
    "GET /static/css/app.css HTTP/1.1",
    "GET /static/js/r/app.js /static/t/ab HTTP/1.1",
    "GET /api/v1/users/me/ HTTP/1.1",
    "GET /api/r/12/ /api/t/ab/ HTTP/1.1",
    "GET /api/sign/ /api/orders/status/ /api/feedback/ HTTP/1.1",
    "GET /signup HTTP/1.1",
    "GET /design/ /design/7/ HTTP/1.1",
    "GET /calendar/list HTTP/1.1",
    "GET /join/my-project/ HTTP/1.1",
    "GET /offers/public/ HTTP/1.1",
    "GET /offerte/ /static/offerte-12.pdf HTTP/1.1",
    "GET /r/1234567890123456789 HTTP/1.1",  # 19 characters: below the short-link floor
    "GET /x/?sort=name&art=1&tokens=2&invited=3 HTTP/1.1",
    "application log mentions token and invite but has no credential path",
]


@pytest.mark.parametrize("line", UNCHANGED)
def test_harmless_lines_stay_unchanged(line):
    assert _redact(line) == line


@pytest.mark.parametrize(("line", "expected"), BUILTIN_CASES)
def test_covered_builtin_shapes_are_unchanged_by_the_extra_stages(line, expected):
    assert _redact(line) == expected


def test_builtin_invite_stage_and_extra_stages_do_not_damage_each_other():
    line = "GET /invite/U/T/ /invitations/IT/?token=TT /join/p/JT HTTP/1.1"
    expected = f"GET /invite/{R}/{R}/ /invitations/{R}/?token={R} /join/p/{R} HTTP/1.1"
    assert _redact(line) == expected
    # Already redacted output stays as it is, whichever stage sees it again.
    assert _redact(expected) == expected
    redacted = f"GET /sign/{R}?token={R} /offers/public/{R}/accept /r/{R} HTTP/1.1"
    assert _redact(redacted) == redacted


def test_without_an_own_list_the_role_renders_todays_four_stages():
    unset = {k: v for k, v in _VARS.items() if k != "promtail_redact_extra_expressions"}
    rendered = Environment().from_string(TEMPLATE.read_text(encoding="utf-8")).render(**unset)
    # `None` is what a bare `promtail_redact_extra_expressions:` in a vars file gives.
    for stages in (_stages(extra=[]), _stages(extra=None), _docker_stages(yaml.safe_load(rendered))):
        replaces = [s["replace"] for s in stages if "replace" in s]
        assert [r["expression"] for r in replaces] == BUILTIN_EXPRESSIONS
        assert all(r["replace"] == R for r in replaces)


def test_extra_stages_follow_the_builtin_ones_and_precede_the_debug_drop():
    stages = _stages()
    kinds = ["replace" if "replace" in s else "drop" for s in stages]
    assert kinds == ["replace"] * (4 + len(EXTRA)) + ["drop"]
    assert [s["replace"]["expression"] for s in stages[:4]] == BUILTIN_EXPRESSIONS
    assert [s["replace"]["expression"] for s in stages[4:-1]] == EXTRA
    assert all(s["replace"]["replace"] == R for s in stages[:-1])


def test_extra_stages_are_rendered_only_when_redaction_is_on():
    assert not any("replace" in s for s in _stages(redact=False))


def test_single_quotes_in_an_expression_survive_yaml_quoting():
    expression = r"/it's/([^/?\s]+)/it''s"
    assert _stages(extra=[expression])[4]["replace"]["expression"] == expression


def test_look_around_and_back_references_are_refused_by_the_helper():
    with pytest.raises(AssertionError):
        _redact("GET /x/y HTTP/1.1", extra=[r"/x/(?!z)(y)"])
    with pytest.raises(AssertionError):
        _redact("GET /x/yy HTTP/1.1", extra=[r"/x/(y)\1"])


def test_a_changed_extra_list_changes_the_compose_config_checksum_label():
    label = "com.biglerconsult.promtail.config-sha256"

    def sha(**overrides):
        return _render_compose(**overrides)["services"]["promtail"]["labels"][label]

    with_extra = sha(promtail_redact_extra_expressions=EXTRA)
    assert sha() != with_extra
    assert with_extra != sha(promtail_redact_extra_expressions=EXTRA[:-1])
    assert with_extra == sha(promtail_redact_extra_expressions=list(EXTRA))
    import hashlib

    rendered = Environment().from_string(TEMPLATE.read_text(encoding="utf-8")).render(
        **{**_VARS, "promtail_redact_extra_expressions": EXTRA})
    assert with_extra == hashlib.sha256(rendered.encode("utf-8")).hexdigest()


def test_the_role_and_its_defaults_carry_no_app_specific_shape():
    defaults = yaml.safe_load((ROLE / "defaults" / "main.yml").read_text(encoding="utf-8"))
    assert defaults["promtail_redact_extra_expressions"] == []
    assert not re.search(r"/(?:sign|offers|calendar|join|story|gk)/", TEMPLATE.read_text(encoding="utf-8"))
