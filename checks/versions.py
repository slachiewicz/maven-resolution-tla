"""Translate version strings, and compare Versions.tla with GenericVersionScheme.

Every pair of the version list and every constraint with every version is
evaluated by the model, on TLC and everystate, and by the Resolver jar of
each Maven distribution. Of the real projects, real/versions.json has every
version string. There each artifact's versions are compared with each other and
with its ranges, and every string with its neighbours in the alphabet.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

QUALIFIERS = {"alpha": -5, "beta": -4, "milestone": -3, "cr": -2, "rc": -2, "snapshot": -1,
              "ga": 0, "final": 0, "release": 0, "sp": 1}


def items(version):
    """GenericVersion.Tokenizer for the subset described in Versions.tla."""
    result = []
    for part in re.split(r"[.\-_]", version):
        # A part splits where digits and other characters meet.
        tokens = re.findall(r"\d+|\D+", part) or ["0"]
        for position, token in enumerate(tokens):
            before_number = position + 1 < len(tokens)
            if token.isdigit():
                if len(token.lstrip("0")) > 9:
                    raise ValueError(f"Number out of bounds in {version}")
                result.append({"kind": "int", "n": int(token), "s": []})
                continue
            token = token.lower()
            if token in ("min", "max"):
                raise ValueError(f"Marker out of bounds in {version}")
            if before_number and token in ("a", "b", "m"):
                token = {"a": "alpha", "b": "beta", "m": "milestone"}[token]
            if token in QUALIFIERS:
                result.append({"kind": "qualifier", "n": QUALIFIERS[token], "s": []})
            else:
                result.append({"kind": "string", "n": 0, "s": [ord(c) for c in token]})
    # The tokenizer stops at the end of the string, so a trailing separator
    # does not add an item.
    return result[:-1] if version[-1:] in tuple(".-_") else result


def constraint(text):
    """GenericVersionScheme.parseVersionConstraint. None for a plain version."""
    if text[:1] not in ("[", "("):
        return None
    ranges = []
    for opening, body, closing in re.findall(r"([\[(])([^\])]*)([\])])", text):
        low, comma, high = body.partition(",")
        if not comma:
            high = low
        ranges.append({"low": items(low.strip()) if low.strip() else [], "lowIn": opening == "[",
                       "high": items(high.strip()) if high.strip() else [], "highIn": closing == "]",
                       "text": low.strip()})
    return ranges


VERSIONS = """1 1.0 1.0.0 2 1.1 1.10 1.2 01 1.01 1-1 1.0.1 1-alpha 1-alpha-1 1.0-alpha-1 1a1 1-a1 1-b2 1-m3
1-beta 1-milestone-1 1-rc 1-rc1 1.0-rc2 1-cr2 1-SNAPSHOT 1.0-SNAPSHOT 1.1-SNAPSHOT 2-SNAPSHOT 1-ga 1.0.Final
1.0.RELEASE 1-sp 1-sp1 1-foo 1-foo-1 1.foo 1-jre 1.0-jre 1.0-android 32.1-jre 32.1-android foo foo-1 rc1 alpha
1.0.0-1 1-0 1.0.0.Final-1 2.0.0-M1 2.0.0-RC1 0 0.0 0.1 1_1 1.x 1.0x1 1-1-1 1.0-0.1""".split()
CONSTRAINTS = """[1] [1.0] [1,2] [1,2) (1,2] (1,2) [1,) (,2] (,2) (1,) [1,1.1],[2,) (,1),(1,) [1-alpha,1] [1.0,1.0.0]
[1-SNAPSHOT,1.1-SNAPSHOT] [0,1-rc1] [,2] (,)""".split()

MODULE = r"""---- MODULE Table ----
EXTENDS Naturals, Integers, Sequences, Json, Versions
VARIABLE done
D == JsonDeserialize("in.json")
ASSUME JsonSerialize("out.json", [r \in {1, 2} |->
    [order |-> [i \in DOMAIN D.v |-> [j \in DOMAIN D.v |-> CompareVersions(r, D.v[i], D.v[j])]],
     inside |-> [i \in DOMAIN D.c |-> [j \in DOMAIN D.v |-> Allows(r, D.c[i], D.v[j])]]]])
Init == done = TRUE
Next == UNCHANGED done
====
"""
JAVA = """import org.eclipse.aether.util.version.GenericVersionScheme;
import org.eclipse.aether.version.*;
public class Table {
    public static void main(String[] a) throws Exception {
        VersionScheme s = new GenericVersionScheme();
        String[] vs = a[0].split(" "), cs = a[1].split(" ");
        for (String x : vs) for (String y : vs)
            System.out.println("V " + Integer.signum(s.parseVersion(x).compareTo(s.parseVersion(y))));
        for (String c : cs) for (String v : vs)
            System.out.println("C " + s.parseVersionConstraint(c).containsVersion(s.parseVersion(v)));
    }
}
"""


PAIRS = r"""---- MODULE Pairs ----
EXTENDS Naturals, Integers, Sequences, Json, Versions
VARIABLE done
D == JsonDeserialize("in.json")
ASSUME JsonSerialize("out.json", [r \in {1, 2} |->
    [order |-> [i \in DOMAIN D.p |-> CompareVersions(r, D.v[D.p[i][1]], D.v[D.p[i][2]])],
     inside |-> [i \in DOMAIN D.q |-> Allows(r, D.c[D.q[i][1]], D.v[D.q[i][2]])]]])
Init == done = TRUE
Next == UNCHANGED done
====
"""
PAIRS_JAVA = """import java.nio.file.*;
import org.eclipse.aether.util.version.GenericVersionScheme;
import org.eclipse.aether.version.*;
public class Pairs {
    public static void main(String[] a) throws Exception {
        VersionScheme s = new GenericVersionScheme();
        for (String line : Files.readAllLines(Path.of(a[0]))) {
            String[] f = line.split("\t");
            System.out.println(f[0] + " " + (f[0].equals("V")
                    ? "" + Integer.signum(s.parseVersion(f[1]).compareTo(s.parseVersion(f[2])))
                    : "" + s.parseVersionConstraint(f[1]).containsVersion(s.parseVersion(f[2]))));
        }
    }
}
"""
NEIGHBOURS = 15


def real(corpus, work):
    """Returns whether a string of the real projects is ordered differently."""
    file = corpus.ROOT / "real/versions.json"
    if not file.exists():
        return False
    known, strings, beyond = json.loads(file.read_text()), {}, []
    for text in sorted({v for row in known.values() for v in row["versions"]}):
        try:
            strings[text] = items(text)
        except ValueError:
            beyond.append(text)
    number = {v: n + 1 for n, v in enumerate(strings)}
    listed = list(strings)
    pairs = {(v, w) for n, v in enumerate(listed) for w in listed[n + 1:n + 1 + NEIGHBOURS]}
    pairs |= {(v, w) for row in known.values() for v in row["versions"] for w in row["versions"] if v < w and {v, w} <= strings.keys()}
    pairs = sorted(pairs)
    ranges = sorted({c for row in known.values() for c in row["ranges"]})
    inside = sorted({(c, v) for row in known.values() for c in row["ranges"] for v in row["versions"] if v in strings})
    (work / "Pairs.tla").write_text(PAIRS)
    (work / "Pairs.cfg").write_text("INIT Init\nNEXT Next\n")
    (work / "Pairs.java").write_text(PAIRS_JAVA)
    (work / "in.json").write_text(json.dumps({
        "v": list(strings.values()), "c": [constraint(c) for c in ranges], "p": [[number[v], number[w]] for v, w in pairs],
        "q": [[ranges.index(c) + 1, number[v]] for c, v in inside]}))
    (work / "pairs.txt").write_text("".join(f"V\t{v}\t{w}\n" for v, w in pairs) + "".join(f"C\t{c}\t{v}\n" for c, v in inside))
    p = subprocess.run(["java", "-Xss64m", "-cp", corpus.TLA, "tlc2.TLC", "Pairs.tla"], cwd=work, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True)
    if p.returncode:
        raise RuntimeError(p.stdout[-6000:])
    failed = False
    for table, (version, (home, *_)) in zip(json.loads((work / "out.json").read_text()), corpus.VERSIONS.items()):
        jars = os.pathsep.join(map(str, (home / "lib").glob("*.jar")))
        lines = subprocess.run(["java", "-cp", jars, "Pairs.java", "pairs.txt"], cwd=work, check=True, stdout=subprocess.PIPE,
                               text=True).stdout.splitlines()
        seen = [int(x[2:]) if x[0] == "V" else x[2:] == "true" for x in lines if x[:2] in ("V ", "C ")]
        wrong = [f"{x} and {y}: model {a}, Resolver {b}" for (x, y), a, b in zip(pairs + inside, table["order"] + table["inside"], seen, strict=True)
                 if a != b]
        print(f"Real projects, Resolver of Maven {version}: {len(strings)} versions, {len(pairs)} orderings, {len(inside)} memberships,"
              f" {len(wrong)} mismatches, {len(beyond)} versions out of bounds")
        for line in wrong[:40]:
            print("MISMATCH", line)
        failed |= bool(wrong)
    if beyond:
        print("Out of bounds:", ", ".join(beyond))
    return failed


def main():
    import corpus
    failed = False
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        shutil.copy(corpus.ROOT / "Versions.tla", work)
        (work / "Table.tla").write_text(MODULE)
        (work / "Table.cfg").write_text("INIT Init\nNEXT Next\n")
        (work / "Table.java").write_text(JAVA)
        (work / "in.json").write_text(json.dumps(
            {"v": [items(v) for v in VERSIONS], "c": [constraint(c) for c in CONSTRAINTS]}))
        tables = []
        for command in (["java", "-cp", corpus.TLA, "tlc2.TLC", "Table.tla"], [corpus.EVERYSTATE, "Table.tla"]):
            p = subprocess.run(command, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if p.returncode:
                raise RuntimeError(p.stdout)
            tables.append(json.loads((work / "out.json").read_text()))
        if tables[0] != tables[1]:
            raise RuntimeError("TLC and everystate disagree on Versions.tla")
        for number, (version, (home, *_)) in enumerate(corpus.VERSIONS.items()):
            jars = os.pathsep.join(map(str, (home / "lib").glob("*.jar")))
            out = subprocess.run(["java", "-cp", jars, "Table.java", " ".join(VERSIONS), " ".join(CONSTRAINTS)],
                                 cwd=work, check=True, stdout=subprocess.PIPE, text=True).stdout.split("\n")
            order = [int(line[2:]) for line in out if line.startswith("V ")]
            inside = [line[2:] == "true" for line in out if line.startswith("C ")]
            n, table = len(VERSIONS), tables[0][number]
            wrong = [f"{x} ? {y}: model {table['order'][i][j]}, Resolver {order[i * n + j]}"
                     for i, x in enumerate(VERSIONS) for j, y in enumerate(VERSIONS)
                     if table["order"][i][j] != order[i * n + j]]
            wrong += [f"{v} in {c}: model {table['inside'][i][j]}, Resolver {inside[i * n + j]}"
                      for i, c in enumerate(CONSTRAINTS) for j, v in enumerate(VERSIONS)
                      if table["inside"][i][j] != inside[i * n + j]]
            print(f"Resolver of Maven {version}: {len(order)} orderings and {len(inside)} memberships,"
                  f" {len(wrong)} mismatches")
            for line in wrong[:40]:
                print("MISMATCH", line)
            failed |= bool(wrong)
        failed |= real(corpus, work)
    sys.exit(failed)


if __name__ == "__main__":
    main()
