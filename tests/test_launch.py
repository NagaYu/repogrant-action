"""Launch tests (v1.0.0, 2026-12-08; sales start v1.0.1, 2026-12-08; v1.0.2, 2026-12-20): the published wording of
the customer documents.

Each test fixes one group of statements made at the first release, so that going back to the pre-publication text,
or claiming something that was not measured, fails here (the same idea as FlagParity's T-10 tests).

  NoMarkers       no pre-publication marker or wording in the published documents and action.yml; no iCloud
                  e-mail address anywhere in the Action's files other than the support alias
  Applicability   the EULA and the paid terms apply to the Action published at NagaYu/repogrant-action from its
                  first release, v1.0.0; version lines; the repository name in the examples
  Disclosures     the measured / not measured list in README.md and the other "not measured / not verified" sentences
  RateLimit       the 429 note in README.md against the retry constants and the summary's cause text
  SalesStart      v1.0.1: the purchase link in the price paragraph, the support alias in the three contact places,
                  the current-release line, and none of the pre-sales sentences left
  Fix102          v1.0.2: the "Changes in v1.0.2" section in README.md lists what a user sees differently
  OasisNotice     P-3: the OASIS SARIF schema fixture ships with OASIS's notice, and is byte-identical to its hash

The forbidden words are put together at run time, so that this file does not contain them itself.
"""
import hashlib
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ACTION = os.path.dirname(HERE)
sys.path.insert(0, ACTION)

from wrapper import licence_verify as LV, render  # noqa: E402

REPO = "NagaYu/repogrant-action"
URL = "<https://github.com/%s>" % REPO
DATE = "2026-12-08"
FIRST = "`v1.0.0` (%s)" % DATE
PUBLISHED = ("README.md", "EULA.md", "LICENSE-PAID-TERMS.md", "SURFACES.md", "DEVELOPMENT.md", "action.yml")
SCHEMA = os.path.join("tests", "fixtures", "sarif-schema-2.1.0.json")
NOTICE = os.path.join("tests", "fixtures", "NOTICE-OASIS-SARIF.txt")
SCHEMA_SHA256 = "c3b4bb2d6093897483348925aaa73af03b3e3f4bd4ca38cef26dcb4212a2682e"
CONTACT = "<https://nagayu-portfolio.nagayu.workers.dev/en>"
CHECKOUT = "https://buy.polar.sh/polar_cl_vm7Odxvbps1De9WnCkCTRSwSVg4joxleRJsn24UTujD"
SUPPORT = "repogrant@icloud.com"
SALES = "v1.0.1"
CURRENT = "v1.0.2"


def read(name):
    with open(os.path.join(ACTION, name), encoding="utf-8") as fh:
        return fh.read()


def flat(text):
    """Blockquote markers removed and whitespace folded, for phrases across wrapped lines."""
    return re.sub(r"\s+", " ", re.sub(r"(?m)^>[ \t]?", "", text))


def section(text, heading):
    m = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(heading), text, re.S | re.M)
    if not m:
        raise AssertionError("section %r not found" % heading)
    return m.group(1)


def forbidden():
    return ["[" + "DRAFT", "LEGAL" + " REVIEW", "[" + "UNSET", "working" + " name", "Not" + " published",
            "not" + " published", "Not in" + " force", "OWNER" + "/REPO", "Local" + " build", "LOCAL" + " BUILD",
            "not for" + " sale yet", "Draft" + " 0"]


class NoMarkers(unittest.TestCase):
    def test_no_markers_left(self):
        for name in PUBLISHED:
            text = read(name)
            for word in forbidden():
                self.assertNotIn(word, text, "%s: %s" % (name, word))

    def test_no_personal_mail_address(self):
        """The only iCloud address in any file of the Action is the support alias (v1.0.1); no personal address."""
        pattern = re.compile(rb"[a-z0-9._%+-]*@" + b"icloud" + rb"\.com")
        for d, dirs, names in os.walk(ACTION):
            dirs[:] = [x for x in dirs if x not in ("__pycache__", ".git")]
            for n in names:
                with open(os.path.join(d, n), "rb") as fh:
                    found = set(pattern.findall(fh.read().lower()))
                self.assertLessEqual(found, {SUPPORT.encode()}, os.path.relpath(os.path.join(d, n), ACTION))


class Applicability(unittest.TestCase):
    def test_eula_applies_from_first_release(self):
        e = flat(read("EULA.md"))
        self.assertTrue(e.startswith("# RepoGrant Action — End User Licence Agreement (free use) "
                                     "**Version 1.1, 2026-12-11.**"), e[:160])
        self.assertIn("This agreement applies to the RepoGrant Action published at %s, from its first release, %s."
                      % (URL, FIRST), e)
        self.assertIn("This agreement covers use of the RepoGrant GitHub Action (%s, \"the Action\")" % URL, e)
        self.assertIn("This includes commercial use: the free tier may be used, free of charge, in repositories of "
                      "companies and other organisations and for commercial work, within the limits of §3.", e)

    def test_terms_apply_from_first_release(self):
        t = flat(read("LICENSE-PAID-TERMS.md"))
        self.assertIn("These terms apply to paid licences for the RepoGrant Action published at %s, from its first "
                      "release, %s." % (URL, FIRST), t)
        self.assertIn("Version: 1.0, %s. The version shown at checkout is the one that applies (§15.1)." % DATE, t)
        self.assertIn("major version 1 (`v1.x` releases) published at %s" % URL, t)
        self.assertIn("merchant of record (Polar), which is the seller of record for the purchase", t)
        self.assertIn("(<https://polar.sh/legal/privacy-policy>)", t)
        for clause in ("14.1 These terms are governed by the laws of Japan.",
                       "14.2 Disputes arising from or in connection with these terms are to be brought before the "
                       "courts of Japan.",
                       "14.3 These terms are written in English. The English text is binding; any translation is "
                       "for convenience only."):
            self.assertIn(clause, t)
        self.assertIn("A change that shortens them does not apply during a Term already purchased", t)

    def test_surfaces_and_readme_banner(self):
        self.assertIn("**Version 1.0, %s**, for the RepoGrant Action 1.x published at %s, from its first release, %s."
                      % (DATE, URL, FIRST), flat(read("SURFACES.md")))
        self.assertIn("**RepoGrant Action v1.0.0, published %s at %s.**" % (DATE, URL), flat(read("README.md")))
        self.assertIn("RepoGrant Action v1.0.0, published %s at %s." % (DATE, URL), flat(read("DEVELOPMENT.md")))

    def test_old_wording_gone(self):
        for name in ("EULA.md", "LICENSE-PAID-TERMS.md", "SURFACES.md"):
            f = flat(read(name))
            for old in ("is not" + " published", "No licence is sold" + " under it yet", "Version: `["):
                self.assertNotIn(old, f, name)

    def test_repository_name_in_examples_and_action_yml(self):
        r = read("README.md")
        self.assertEqual(r.count("- uses: %s@v1" % REPO), 4)
        self.assertEqual(len(re.findall(r"- uses: (?!actions/checkout@|github/codeql-action/)", r)), 4)
        a = read("action.yml")
        self.assertTrue(a.startswith("# RepoGrant GitHub Action v1, published %s at https://github.com/%s.\n"
                                     % (DATE, REPO)))
        self.assertIn("\nname: 'RepoGrant'\n", a)
        self.assertIn("\ndescription: 'Effective agent authority a repository grants, per tool, under each tool''s "
                      "documented semantics.'\n", a)

    def test_legal_disclaimers_kept(self):
        for name in ("EULA.md", "LICENSE-PAID-TERMS.md"):
            f = flat(read(name))
            self.assertIn("**not legal advice**", f, name)
            self.assertRegex(f, r"ha(s|ve) not been reviewed by a lawyer", name)
        self.assertIn("Nothing here is legal advice.", flat(read("README.md")))


class Disclosures(unittest.TestCase):
    readme = read("README.md")

    def test_measured_and_not_measured(self):
        runs = flat(section(self.readme, "How the Action runs"))
        self.assertIn("Tested on GitHub's hosted runners `ubuntu-latest`, `windows-latest` and `macos-latest` "
                      "(2026-12-06;", runs)
        self.assertIn("in the free tier, with 33 trees", runs)
        self.assertIn("The paid tier has been run on GitHub's Linux runner with a production licence key (2026-11-30: "
                      "`PAID_VERIFIED`, then `PAID_CACHED` from the cache).", runs)
        m = re.search(r"Not measured on GitHub's runners yet: (.*?)\.(?: -| *$)", runs)
        self.assertIsNotNone(m, "the not-measured list is missing")
        self.assertEqual(m.group(1),
                         "the paid tier on Windows and macOS (SARIF, JUnit, the gate and the exit codes; covered by the "
                         "Action's tests with a stand-in for the Windows interpreter, not by a run on GitHub); "
                         "`mode: diff` and `mode: org` on Windows and macOS (in the free tier they run as `scan`); "
                         "pull requests from forks; "
                         "uploading the SARIF file to code scanning and how code scanning shows it")
        self.assertIn("what has not been measured yet is listed under \"How the Action runs\"", flat(self.readme))

    def test_other_disclosures(self):
        r, t = flat(self.readme), flat(read("LICENSE-PAID-TERMS.md"))
        for phrase in ("The upload and how code scanning shows these results have not been tried yet.",
                       "How code scanning shows results with no location has not been measured.",
                       "Whether code scanning reads `baselineState` has not been measured; if it does not, `absent` "
                       "results may show as ordinary alerts."):
            self.assertIn(phrase, r)
        self.assertNotIn("The Action is not listed on GitHub Marketplace.", r)
        self.assertIn("Whether the merchant of record revokes the key itself on a refund has not been verified.", t)
        self.assertIn("The Action is listed on GitHub Marketplace.", flat(read("EULA.md")))
        self.assertIn("Whether `tools.sandbox: false` should count as a configured sandbox is an open question about "
                      "the detector; this Action does not change it.", flat(read("SURFACES.md")))


class RateLimit(unittest.TestCase):
    def test_429_note(self):
        r = flat(read("README.md"))
        self.assertNotIn("(network failure, timeout, rate limit, server error)", r)
        self.assertIn("If the licence service does not answer (network failure, timeout, server error), answers that "
                      "it is limiting requests (HTTP 429), or its answer cannot be read, the run keeps the paid "
                      "features on (`PAID_UNVERIFIED`)", r)
        self.assertIn("\"no answer in time\" (also shown for a rate limit)", r)
        self.assertIn("When the rate limit asks to wait longer than the time left (Polar's limit blocks an address for "
                      "about 60 seconds, measured 2026-11-30), the Action does not wait.", r)
        self.assertIn("Polar's rate limit is per IP address (measured 2026-11-30).", r)
        self.assertIn("at most %d requests are made, within %d seconds in all" % (LV.MAX_ATTEMPTS,
                                                                                    int(LV.TOTAL_BUDGET_S)), r)
        # a 429 is TRANSIENT, the licence step records it as "no_answer", and the summary says "did not answer in time"
        self.assertEqual(render.unverified_text({"unverified_cause": "no_answer"}),
                         "the licence service did not answer in time")


class SalesStart(unittest.TestCase):
    """v1.0.1 (2026-12-08): sales started. The purchase link and the support alias replace the pre-sales sentences."""

    def test_purchase_link(self):
        r = read("README.md")
        price = flat(section(r, "Free and paid"))
        self.assertIn("**US$240 per GitHub account for 12 months**", price)
        self.assertIn("The merchant of record is Polar. Buy a licence key: <%s>" % CHECKOUT, price)
        self.assertEqual(r.count("buy.polar.sh"), 1)
        self.assertEqual(r.count(CHECKOUT), 1)
        for name in PUBLISHED:
            if name != "README.md":
                self.assertNotIn("buy.polar.sh", read(name), name)

    def test_support_address(self):
        self.assertIn("Contact for questions and reports: %s." % SUPPORT, flat(section(read("README.md"), "Limits")))
        self.assertEqual(flat(section(read("EULA.md"), "9. Contact")).strip(), "Questions and reports: %s." % SUPPORT)
        self.assertIn("\n7.5 Reports go to %s.\n" % SUPPORT, read("LICENSE-PAID-TERMS.md"))
        for name in PUBLISHED:
            self.assertNotIn(CONTACT, read(name), name)

    def test_pre_sales_sentences_gone(self):
        old = ["Sales have not" + " started", "the purchase link will be" + " given", "A dedicated support e-mail" +
               " address", "will be provided when sales" + " start", "Until sales" + " start",
               "Until sales of paid licences" + " start", "Still to do by the owner: Polar's" + " review",
               "No licence is sold" + " until"]
        for name in PUBLISHED:
            f = flat(read(name))
            for s in old:
                self.assertNotIn(s, f, "%s: %s" % (name, s))

    def test_current_release(self):
        # v1.0.2 (2026-12-20): the release line names v1.0.2; the sales start stays recorded as v1.0.1
        self.assertIn("Current release: `%s` (2026-12-20, fixes in the gate, symbolic links and step outputs; major "
                      "tag `v1`). Licence keys are on sale since `%s` (2026-12-08)." % (CURRENT, SALES),
                      flat(read("README.md")))
        self.assertIn("Licence keys on sale since `%s` (2026-12-08: the purchase link and the support address)."
                      % SALES, flat(read("DEVELOPMENT.md")))
        self.assertIn("Current release: `%s` (2026-12-20, wrapper fixes:" % CURRENT, flat(read("DEVELOPMENT.md")))
        self.assertIn("Sales started on 2026-12-08 (`%s`), when all of these held:" % SALES,
                      flat(read("DEVELOPMENT.md")))
        for name in PUBLISHED:
            self.assertNotIn("Current release: `%s`" % SALES, flat(read(name)), name)


class Fix102(unittest.TestCase):
    """v1.0.2 (2026-12-20): what a user sees differently is disclosed in README.md."""

    def test_changes_section(self):
        c = flat(section(read("README.md"), "Changes in v1.0.2"))
        self.assertIn("The bundled detector (`2da116d`), the verdict of every tree it judges, the price, the terms and "
                      "the licence handling are unchanged.", c)
        for phrase in ("**Paid `scan`**", "**Paid `org`**", "**Paid `diff`**", "symbolic link out of the tree",
                       "`out-dir` is inside the workspace and passes through a symbolic link",
                       "a step output value containing a line break no longer loses the exit code"):
            self.assertIn(phrase, c)


class OasisNotice(unittest.TestCase):
    def test_fixture_and_notice(self):
        self.assertEqual(sorted(os.listdir(os.path.join(ACTION, "tests", "fixtures"))),
                         ["NOTICE-OASIS-SARIF.txt", "sarif-schema-2.1.0.json"])
        with open(os.path.join(ACTION, SCHEMA), "rb") as fh:
            self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), SCHEMA_SHA256)
        n = read(NOTICE)
        self.assertTrue(n.startswith("NOTICE for tests/fixtures/sarif-schema-2.1.0.json\n"))
        self.assertIn("(sha256 %s)" % SCHEMA_SHA256, flat(n))
        self.assertIn("It is included unmodified, byte for byte", flat(n))
        self.assertIn("\nCopyright © OASIS Open 2023. All Rights Reserved.\n", n)
        self.assertIn("provided that the above copyright notice and this section are included on all such copies and "
                      "derivative works.", flat(n))
        self.assertIn("errata01/os/schemas/sarif-schema-2.1.0.json", n)
        self.assertIn("`tests/fixtures/NOTICE-OASIS-SARIF.txt`", flat(read("README.md")))
        self.assertIn("`tests/fixtures/NOTICE-OASIS-SARIF.txt`", flat(read("LICENSE-PAID-TERMS.md")))


if __name__ == "__main__":
    unittest.main()
