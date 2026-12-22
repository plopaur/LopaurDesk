#!/usr/bin/env python3
"""Rebrand the source tree and the Windows dist folder for a custom client build.

Every replacement must match exactly once. When upstream changes one of the
patched lines the build fails here instead of shipping a half-branded client.

Values come from the environment:
  CUSTOM_APP_NAME       app name, also the exe name (required)
  CUSTOM_COMPANY        company shown in file properties (required)
  RENDEZVOUS_SERVER     ID server, host or host:port (required)
  RS_PUB_KEY            public key of the ID server (required)
  API_SERVER            API server URL, may be empty
  CUSTOM_CONFIG_PUBLIC_KEY  public key that custom.txt must be signed with (required)
  CUSTOM_WEBSITE_URL    website linked in the About tab (required)
  CUSTOM_PRIVACY_URL    privacy statement, linked in the About tab, the main window and
                        the install dialog (required)
  CUSTOM_SOURCE_URL     source code of this build, linked in the About tab (required, AGPL)
  CUSTOM_CLIENT_CONFIG  signed custom.txt content (required for `dist`); its
                        "app-name", if set, names the exe in place of CUSTOM_APP_NAME
"""

import argparse
import base64
import json
import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BRANDING_DIR = Path(__file__).resolve().parent / "branding"

APP_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
SERVER_RE = re.compile(r"^[A-Za-z0-9.\-]+(:[0-9]{1,5})?$")
KEY_RE = re.compile(r"^[A-Za-z0-9+/]{43}=$")
API_RE = re.compile(r"^https?://[A-Za-z0-9.\-]+(:[0-9]{1,5})?/?$")
# The company also lands in a Dart string, so no quotes, backslash or `$`.
COMPANY_RE = re.compile(r"^[^\"'\\$\x00-\x1f]{1,64}$")
URL_RE = re.compile(r"^https://[A-Za-z0-9.\-]+(/[A-Za-z0-9._~/\-]*)?$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")

UPSTREAM_COPYRIGHT = "Copyright © 2026 Purslane Tech Pte. Ltd. All rights reserved."
UPSTREAM_CONFIG_KEY = "5Qbwsde3unUcJBtrx9ZkvUmwFNoExHzpryHuPUdqlWM="
# Brand blue of lopaur.com, in place of RustDesk's blue in the About box, on
# the app's own buttons, beside the ID and password in the main window and as
# the accent and primary color of the light and dark theme.
BRAND_COLOR = "0xFF1F4E79"
# Label shown above "support-phone" from custom.txt.
SUPPORT_PHONE_KEY = "Please call:"
# Own texts for the client's language: the label above and suggested values for
# "quit-button-text", which goes through translate() too. They are added to
# src/lang/<code>.rs; English needs no entry, other languages show the key.
TRANSLATIONS = {
    "de": {
        SUPPORT_PHONE_KEY: "Bitte anrufen:",
        "End remote support": "Fernwartung beenden",
    },
}

# Optional branding files, copied into the dist folder where RustDesk looks for
# a custom client's icon and logos at runtime.
RUNTIME_ASSETS = ["icon.ico", "icon.png", "logo.png", "logo_light.png", "logo_dark.png"]


def fail(msg):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


def env(name, pattern=None, required=True):
    value = os.environ.get(name, "").strip()
    if not value:
        if required:
            fail(f"{name} is not set")
        return value
    if pattern and not pattern.match(value):
        fail(f"{name} has an invalid format")
    return value


def replace_once(rel_path, old, new):
    path = ROOT / rel_path
    data = path.read_bytes()
    # The Windows runner checks out with CRLF; match multi-line text either way.
    nl = "\r\n" if b"\r\n" in data else "\n"
    old_b = old.replace("\n", nl).encode("utf-8")
    new_b = new.replace("\n", nl).encode("utf-8")
    count = data.count(old_b)
    if count != 1:
        fail(f"{rel_path}: expected one occurrence of {old!r}, found {count}")
    path.write_bytes(data.replace(old_b, new_b))
    print(f"patched {rel_path}")


def insert_after_once(rel_path, anchor, lines):
    replace_once(rel_path, anchor, anchor + "".join("\n" + line for line in lines))


def prebuild():
    app = env("CUSTOM_APP_NAME", APP_NAME_RE)
    if app.lower() == "rustdesk":
        fail("CUSTOM_APP_NAME must differ from RustDesk, custom client mode depends on it")
    company = env("CUSTOM_COMPANY", COMPANY_RE)
    server = env("RENDEZVOUS_SERVER", SERVER_RE)
    key = env("RS_PUB_KEY", KEY_RE)
    api = env("API_SERVER", API_RE, required=False)
    config_key = env("CUSTOM_CONFIG_PUBLIC_KEY", KEY_RE)
    website = env("CUSTOM_WEBSITE_URL", URL_RE)
    privacy = env("CUSTOM_PRIVACY_URL", URL_RE)
    source = env("CUSTOM_SOURCE_URL", URL_RE)
    # Set by GitHub Actions to the commit being built.
    commit = env("GITHUB_SHA", COMMIT_RE, required=False)[:9]
    # The AGPL requires keeping the original notice, so the company is only added.
    modifications = f"Modifications © {company}"
    copyright_ = f"{UPSTREAM_COPYRIGHT} {modifications}"

    hbb = "libs/hbb_common/src/config.rs"
    replace_once(hbb, 'RwLock::new("RustDesk".to_owned());', f'RwLock::new("{app}".to_owned());')
    replace_once(hbb, '&["rs-ny.rustdesk.com"];', f'&["{server}"];')
    replace_once(hbb, '"OeVuKk5nlHiXp+APNn0Y3pC1Iwpwn44JGqrQCsWqmBw="', f'"{key}"')

    common = "src/common.rs"
    replace_once(common, '"https://admin.rustdesk.com".to_owned()', f'"{api}".to_owned()')
    replace_once(common, f'const KEY: &str = "{UPSTREAM_CONFIG_KEY}";', f'const KEY: &str = "{config_key}";')
    # With the server in custom.txt the client would guess an API server on port
    # 21114 of it and send heartbeats there. Use one only if "api-server" names it.
    replace_once(
        common,
        "    let s0 = get_custom_rendezvous_server(custom);\n    if !s0.is_empty() {",
        "    let s0 = get_custom_rendezvous_server(custom);\n    if !s0.is_empty() {\n"
        "        if is_custom_client() {\n            return String::new();\n        }",
    )
    # Without this the client asks RustDesk's update server and could replace
    # itself with the stock build.
    insert_after_once(
        common,
        "pub async fn do_check_software_update() -> hbb_common::ResultType<()> {",
        ["    if crate::is_custom_client() {", "        return Ok(());", "    }"],
    )

    for cargo in ["Cargo.toml", "libs/portable/Cargo.toml"]:
        replace_once(cargo, f'LegalCopyright = "{UPSTREAM_COPYRIGHT}"', f'LegalCopyright = "{copyright_}"')
        replace_once(cargo, 'ProductName = "RustDesk"', f'ProductName = "{app}"')
        replace_once(cargo, 'FileDescription = "RustDesk Remote Desktop"', f'FileDescription = "{app}"')
        replace_once(cargo, 'OriginalFilename = "rustdesk.exe"', f'OriginalFilename = "{app}.exe"')
        insert_after_once(cargo, f'OriginalFilename = "{app}.exe"', [f'CompanyName = "{company}"'])

    rc = "flutter/windows/runner/Runner.rc"
    replace_once(rc, '"CompanyName", "Purslane Tech Pte. Ltd."', f'"CompanyName", "{company}"')
    replace_once(rc, '"FileDescription", "RustDesk Remote Desktop"', f'"FileDescription", "{app}"')
    replace_once(rc, '"InternalName", "rustdesk"', f'"InternalName", "{app}"')
    replace_once(rc, f'"LegalCopyright", "{UPSTREAM_COPYRIGHT}"', f'"LegalCopyright", "{copyright_}"')
    replace_once(rc, '"OriginalFilename", "rustdesk.exe"', f'"OriginalFilename", "{app}.exe"')
    replace_once(rc, '"ProductName", "RustDesk"', f'"ProductName", "{app}"')

    # A "support-hint" string in custom.txt is shown under the ID/password tip,
    # and a "support-phone" below it with a translated label; without them the
    # window is unchanged.
    insert_after_once(
        "flutter/lib/desktop/pages/desktop_home_page.dart",
        "            Text(\n"
        '              translate("desk_tip"),\n'
        "              overflow: TextOverflow.clip,\n"
        "              style: Theme.of(context).textTheme.bodySmall,\n"
        "            ),",
        [
            "          if (!isOutgoingOnly &&",
            '              bind.mainGetHardOption(key: "support-hint").isNotEmpty)',
            "            Padding(",
            "              padding: const EdgeInsets.only(top: 10.0),",
            "              child: SelectableText(",
            '                bind.mainGetHardOption(key: "support-hint"),',
            "                style: Theme.of(context)",
            "                    .textTheme",
            "                    .bodyMedium",
            "                    ?.copyWith(fontWeight: FontWeight.bold),",
            "              ),",
            "            ),",
            "          if (!isOutgoingOnly &&",
            '              bind.mainGetHardOption(key: "support-phone").isNotEmpty)',
            "            Padding(",
            "              padding: const EdgeInsets.only(top: 10.0),",
            "              child: SelectableText(",
            f"                '${{translate(\"{SUPPORT_PHONE_KEY}\")}}\\n'",
            """                    '${bind.mainGetHardOption(key: "support-phone")}',""",
            "                style: Theme.of(context)",
            "                    .textTheme",
            "                    .bodyMedium",
            "                    ?.copyWith(fontWeight: FontWeight.bold),",
            "              ),",
            "            ),",
            "          if (!isOutgoingOnly)",
            "            InkWell(",
            f"              onTap: () => launchUrl(Uri.parse('{privacy}')),",
            "              child: Text(",
            "                translate('Privacy Statement'),",
            "                style: Theme.of(context)",
            "                    .textTheme",
            "                    .bodySmall",
            "                    ?.copyWith(decoration: TextDecoration.underline),",
            "              ),",
            "            ).marginOnly(top: 8.0),",
        ],
    )

    # A "quit-button-text" from custom.txt is translated like the default "Quit",
    # so it can be one of the keys in TRANSLATIONS; any other text shows as is.
    replace_once(
        "flutter/lib/desktop/pages/desktop_home_page.dart",
        "child: Text(quitButtonText.isEmpty ? translate('Quit') : quitButtonText),",
        "child: Text(translate(quitButtonText.isEmpty ? 'Quit' : quitButtonText)),",
    )
    for lang, texts in TRANSLATIONS.items():
        entries = "".join(f'        ("{key}", "{value}"),\n' for key, value in texts.items())
        replace_once(
            f"src/lang/{lang}.rs",
            "    ].iter().cloned().collect();",
            entries + "    ].iter().cloned().collect();",
        )

    # About tab: own links, the company below RustDesk's copyright, and the AGPL
    # source link in place of RustDesk's slogan.
    about = "flutter/lib/desktop/pages/desktop_setting_page.dart"
    replace_once(about, "launchUrlString('https://rustdesk.com/privacy.html');", f"launchUrlString('{privacy}');")
    replace_once(about, "launchUrlString('https://rustdesk.com');", f"launchUrlString('{website}');")
    replace_once(about, "} Purslane Tech Pte. Ltd.\\n$license'", f"}} Purslane Tech Pte. Ltd.\\n{modifications}\\n$license'")
    replace_once(about, "translate('Slogan_tip'),", "'Based on RustDesk (AGPL-3.0)',")
    replace_once(about, "BoxDecoration(color: Color(0xFF2c8cff))", f"BoxDecoration(color: Color({BRAND_COLOR}))")
    if commit:
        replace_once(
            about,
            "child: Text('${translate('Version')}: $version')",
            f"child: Text('${{translate('Version')}}: $version ({commit})')",
        )
    insert_after_once(
        about,
        "                    translate('Website'),\n"
        "                    style: linkStyle,\n"
        "                  ).marginSymmetric(vertical: 4.0)),",
        [
            "              InkWell(",
            "                  onTap: () {",
            f"                    launchUrlString('{source}');",
            "                  },",
            "                  child: Text(",
            "                    translate('Source code'),",
            "                    style: linkStyle,",
            "                  ).marginSymmetric(vertical: 4.0)),",
        ],
    )

    # The install dialog of an installable client links the privacy statement too.
    install = "flutter/lib/desktop/pages/install_page.dart"
    replace_once(install, "'https://rustdesk.com/privacy.html'),", f"'{privacy}'),")
    replace_once(install, "message: 'https://rustdesk.com/privacy.html',", f"message: '{privacy}',")

    # Settings sidebar: the dark brand blue is hard to read as text on the dark
    # theme, so the selected entry gets it as background with white text, and
    # the "Settings" title turns white there.
    replace_once(
        about,
        "      style: const TextStyle(\n"
        "        color: _accentColor,\n"
        "        fontSize: _kTitleFontSize,",
        "      style: TextStyle(\n"
        "        color: Theme.of(context).brightness == Brightness.dark\n"
        "            ? Colors.white\n"
        "            : _accentColor,\n"
        "        fontSize: _kTitleFontSize,",
    )
    replace_once(
        about,
        "      return SizedBox(\n"
        "        width: _kTabWidth,\n"
        "        height: _kTabHeight,\n"
        "        child: InkWell(",
        "      return Container(\n"
        "        width: _kTabWidth,\n"
        "        height: _kTabHeight,\n"
        "        color: selected ? _accentColor : null,\n"
        "        child: InkWell(",
    )
    replace_once(
        about,
        "              selected ? tab.selected : tab.unselected,\n"
        "              color: selected ? _accentColor : null,",
        "              selected ? tab.selected : tab.unselected,\n"
        "              color: selected ? Colors.white : null,",
    )
    replace_once(
        about,
        "              translate(tab.label),\n"
        "              style: TextStyle(\n"
        "                  color: selected ? _accentColor : null,",
        "              translate(tab.label),\n"
        "              style: TextStyle(\n"
        "                  color: selected ? Colors.white : null,",
    )
    # Updates are off in this build, so the "Auto update" checkbox of an
    # installed client would do nothing.
    replace_once(
        about,
        "    final showAutoUpdate = (isWindows && bind.mainIsInstalled()) ||",
        "    final showAutoUpdate = (isWindows && bind.mainIsInstalled() && !bind.isCustomClient()) ||",
    )
    # The client counts as self-hosted once custom.txt names the server, which
    # would add switches for insecure TLS and for UDP, which the open source
    # server needs.
    replace_once(
        about,
        "                    if (isUsingPublicServer) {",
        "                    if (isUsingPublicServer || bind.isCustomClient()) {",
    )
    # A WebRTC switch the config locks only shows a grayed-out checkbox.
    replace_once(
        about,
        "      if (!incomingOnly) ...webrtcOptions(context),",
        "      if (!incomingOnly && !isOptionFixed(kOptionEnableWebrtc))\n"
        "        ...webrtcOptions(context),",
    )

    replace_once(
        "flutter/lib/common.dart",
        "static const Color button = Color(0xFF2C8CFF);",
        f"static const Color button = Color({BRAND_COLOR});",
    )
    theme = "flutter/lib/common.dart"
    brand_rgb = BRAND_COLOR[4:]
    replace_once(theme, "static const Color accent = Color(0xFF0071FF);", f"static const Color accent = Color({BRAND_COLOR});")
    replace_once(theme, "static const Color accent50 = Color(0x770071FF);", f"static const Color accent50 = Color(0x77{brand_rgb});")
    replace_once(theme, "static const Color accent80 = Color(0xAA0071FF);", f"static const Color accent80 = Color(0xAA{brand_rgb});")
    replace_once(
        theme,
        "primary: Colors.blue, secondary: accent, background: grayBg),",
        f"primary: Color({BRAND_COLOR}), secondary: accent, background: grayBg),",
    )
    replace_once(
        theme,
        "      primary: Colors.blue,\n      secondary: accent,\n      background: Color(0xFF24252B),",
        f"      primary: Color({BRAND_COLOR}),\n      secondary: accent,\n      background: Color(0xFF24252B),",
    )
    home = "flutter/lib/desktop/pages/desktop_home_page.dart"
    replace_once(
        home,
        "decoration: const BoxDecoration(color: MyTheme.accent),",
        f"decoration: const BoxDecoration(color: Color({BRAND_COLOR})),",
    )
    replace_once(
        home,
        "            decoration: BoxDecoration(color: MyTheme.accent),",
        f"            decoration: BoxDecoration(color: Color({BRAND_COLOR})),",
    )
    # The light gray password icons are barely visible on the light theme.
    for hover, indent in (("refreshHover", 38), ("editHover", 36)):
        pad = " " * indent
        replace_once(
            home,
            f"color: {hover}.value\n{pad}? textColor\n{pad}: Color(0xFFDDDDDD),",
            f"color: {hover}.value\n{pad}? textColor\n{pad}: Theme.of(context).brightness == Brightness.dark\n"
            f"{pad}    ? Color(0xFFDDDDDD)\n{pad}    : Color(0xFF757575),",
        )
    # The settings gear of the outgoing-only window, colored like the
    # password icons above.
    replace_once(
        home,
        "                        color: _editHover.value\n"
        "                            ? textColor\n"
        "                            : Colors.grey.withOpacity(0.5),",
        "                        color: _editHover.value\n"
        "                            ? textColor\n"
        "                            : Theme.of(context).brightness == Brightness.dark\n"
        "                                ? Color(0xFFDDDDDD)\n"
        "                                : Color(0xFF757575),",
    )
    # Quality monitor: name the transport of the session, which the desktop
    # client otherwise only shows in the tooltip of the session tab.
    overlay = "flutter/lib/common/widgets/overlay.dart"
    insert_after_once(
        overlay,
        "  QualityMonitor(this.qualityMonitorModel);",
        [
            "",
            "  String _transport(FfiModel ffiModel) {",
            "    final type = ffiModel.cachedPeerData.streamType == 'Relay'",
            "        ? 'TCP'",
            "        : ffiModel.cachedPeerData.streamType;",
            "    final kind = ffiModel.direct == true ? 'Direct' : 'Relay';",
            "    return type.isEmpty ? kind : '$kind ($type)';",
            "  }",
        ],
    )
    insert_after_once(
        overlay,
        "                      _row(\"Chroma\", qualityMonitorModel.data.chroma ?? '-'),",
        [
            "                      if (!isWeb &&",
            "                          qualityMonitorModel.parent.target?.ffiModel.direct !=",
            "                              null)",
            "                        _row(\"Connection\",",
            "                            _transport(qualityMonitorModel.parent.target!.ffiModel)),",
        ],
    )
    # Install and help cards: the same brand gradient as the connection card.
    replace_once(
        home,
        "                  Color.fromARGB(255, 226, 66, 188),\n"
        "                  Color.fromARGB(255, 244, 114, 124),",
        "                  Color(0xFF2F75B6),\n"
        f"                  Color({BRAND_COLOR}),",
    )
    # The brand blue is too dark for the tab icons on the dark title bar: they
    # take the color of the tab label, like the icons of the settings sidebar.
    replace_once(
        "flutter/lib/desktop/widgets/tabbar_widget.dart",
        "      selectedTabIconColor: MyTheme.accent,\n"
        "      unSelectedTabIconColor: Color.fromARGB(255, 30, 65, 98),",
        "      selectedTabIconColor: Colors.white,\n"
        "      unSelectedTabIconColor: Color.fromARGB(255, 192, 192, 192),",
    )
    # On the light theme the outlined icon of an inactive tab is brand blue too.
    replace_once(
        "flutter/lib/desktop/widgets/tabbar_widget.dart",
        "      unSelectedTabIconColor: Color.fromARGB(255, 162, 203, 241),",
        f"      unSelectedTabIconColor: Color({BRAND_COLOR}),",
    )
    # Card of the incoming connection: from a lighter shade of the brand blue
    # down to the brand blue itself.
    replace_once(
        "flutter/lib/desktop/pages/server_page.dart",
        "            Color(0xff00bfe1),\n            Color(0xff0071ff),",
        f"            Color(0xFF2F75B6),\n            Color({BRAND_COLOR}),",
    )

    icon = BRANDING_DIR / "icon.ico"
    if icon.is_file():
        for dst in ["res/icon.ico", "res/tray-icon.ico", "flutter/windows/runner/resources/app_icon.ico"]:
            shutil.copyfile(icon, ROOT / dst)
            print(f"replaced {dst}")


def dist(dist_dir):
    app = env("CUSTOM_APP_NAME", APP_NAME_RE)
    config = env("CUSTOM_CLIENT_CONFIG")
    try:
        signed = base64.b64decode(config, validate=True)
    except ValueError:
        fail("CUSTOM_CLIENT_CONFIG is not valid base64")
    if len(signed) <= 64:
        fail("CUSTOM_CLIENT_CONFIG is too short to be a signed config")
    # The packer extracts to a folder named after the exe, so clients with their
    # own app-name also get their own folder.
    try:
        client_name = json.loads(signed[64:]).get("app-name", "")
    except ValueError:
        fail("CUSTOM_CLIENT_CONFIG does not hold a json config")
    if client_name:
        if not isinstance(client_name, str) or not APP_NAME_RE.match(client_name):
            fail("app-name in CUSTOM_CLIENT_CONFIG has an invalid format")
        app = client_name
    github_env = os.environ.get("GITHUB_ENV")
    if github_env:
        with open(github_env, "a", encoding="utf-8") as f:
            f.write(f"CLIENT_NAME={client_name}\n")

    dist_dir = Path(dist_dir)
    exe = dist_dir / "rustdesk.exe"
    if not exe.is_file():
        fail(f"{exe} not found")
    exe.rename(dist_dir / f"{app}.exe")
    print(f"renamed rustdesk.exe to {app}.exe")

    (dist_dir / "custom.txt").write_text(config, encoding="utf-8")
    print("wrote custom.txt")

    assets = dist_dir / "data" / "flutter_assets" / "assets"
    for name in RUNTIME_ASSETS:
        src = BRANDING_DIR / name
        if src.is_file():
            assets.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, assets / name)
            print(f"added {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prebuild", help="patch the source tree before building")
    p_dist = sub.add_parser("dist", help="brand the built dist folder before packing")
    p_dist.add_argument("dist_dir")
    args = parser.parse_args()
    if args.cmd == "prebuild":
        prebuild()
    else:
        dist(args.dist_dir)


if __name__ == "__main__":
    main()
