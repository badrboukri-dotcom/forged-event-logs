#!/usr/bin/env python3
"""Zenodo helper for the MAIDSS 2027 code release (standard library only).

The personal access token is read from ~/.zenodo_token and is never printed.
Create it on zenodo.org: avatar > Applications > Personal access tokens > New token,
scopes deposit:write and deposit:actions.

  python3 release/zenodo.py reserve   # private draft from .zenodo.json with a RESERVED DOI
                                       # (nothing public; the draft can be deleted)
  python3 release/zenodo.py apply     # write the reserved DOI into CITATION.cff, README.md,
                                       # paper/references.bib and the paper's availability text
  python3 release/zenodo.py update    # push edited .zenodo.json metadata to the draft (still private)
  python3 release/zenodo.py newversion  # after a publish: private draft for the next VERSION, files removed
  python3 release/zenodo.py upload F  # upload the release archive F to the draft
  python3 release/zenodo.py publish --yes-publish   # PERMANENT: makes the record public
  python3 release/zenodo.py discard   # delete the draft (only before publishing)
State (deposition id, DOI, links) is kept in release/zenodo_state.json.
"""
import json
import pathlib
import sys
import urllib.request

API = "https://zenodo.org/api"
ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = ROOT / "release" / "zenodo_state.json"
VERSION = "1.1"


def _token():
    t = (pathlib.Path.home() / ".zenodo_token").read_text().strip()
    if not t:
        sys.exit("~/.zenodo_token is empty")
    return t


def _call(method, url, data=None, ctype="application/json"):
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {_token()}", "Content-Type": ctype, "User-Agent": "zenodo-release/1.0"})
    with urllib.request.urlopen(req, timeout=600) as r:
        body = r.read()
    return json.loads(body) if body else {}


def _metadata():
    z = json.loads((ROOT / ".zenodo.json").read_text())
    return {"title": z["title"], "upload_type": "software", "description": z["description"],
            "creators": z["creators"], "license": "mit", "keywords": z["keywords"],
            "related_identifiers": z["related_identifiers"], "access_right": "open",
            "version": VERSION, "prereserve_doi": True, **({"notes": z["notes"]} if z.get("notes") else {})}


def update():
    """Push the current .zenodo.json metadata to the unpublished draft; the reserved DOI must not change."""
    st = json.loads(STATE.read_text())
    if st.get("published"):
        sys.exit("already published: use a new version instead")
    _call("PUT", f"{API}/deposit/depositions/{st['id']}", json.dumps({"metadata": _metadata()}).encode())
    d = _call("GET", f"{API}/deposit/depositions/{st['id']}")
    doi = d["metadata"].get("prereserve_doi", {}).get("doi")
    print("draft metadata updated; reserved DOI", doi, "(unchanged)" if doi == st["doi"] else "CHANGED: run apply again")


def reserve():
    if STATE.exists():
        print("already reserved:", json.loads(STATE.read_text())["doi"])
        return
    d = _call("POST", f"{API}/deposit/depositions", json.dumps({"metadata": _metadata()}).encode())
    st = {"id": d["id"], "doi": d["metadata"]["prereserve_doi"]["doi"], "conceptrecid": d.get("conceptrecid"),
          "bucket": d["links"]["bucket"], "html": d["links"]["html"], "published": False}
    STATE.write_text(json.dumps(st, indent=1) + "\n")
    print("reserved DOI", st["doi"], "| private draft:", st["html"])


def apply():
    st = json.loads(STATE.read_text())
    doi = st["doi"]
    cff = ROOT / "CITATION.cff"
    s = cff.read_text()
    s = s.replace("# After the Zenodo release: add   doi: 10.5281/zenodo.XXXXXXX   (the concept DOI)\n", "")
    if "\ndoi:" not in s:
        s = s.replace("license: MIT\n", f"license: MIT\nversion: \"{VERSION}\"\ndoi: {doi}\n")
    cff.write_text(s)
    rd = ROOT / "README.md"
    s = rd.read_text().replace("archived release (Zenodo DOI to be added).",
                               f"archived release, doi:{doi} (https://doi.org/{doi}).")
    rd.write_text(s)
    bib = ROOT / "paper" / "references.bib"
    s = bib.read_text()
    if "@misc{boukri2026code," not in s:
        s += ("\n@misc{boukri2026code,\n  author       = {Boukri, Badr and Sba{\\\"i}, Hanae},\n"
              "  title        = {Can Process Mining Catch a Forged Event Log? Code and Results},\n"
              f"  howpublished = {{Zenodo, version {VERSION}}},\n  year         = {{2026}},\n"
              f"  doi          = {{{doi}}}\n}}\n")
        bib.write_text(s)
    tex = ROOT / "paper" / "MAIDSS27-paper.tex"
    s = tex.read_text()
    old = ("archived at \\tbd{} \\plan{(Zenodo concept DOI of the GitHub release v1.0, to be\n"
           "created by the authors before submission)}.")
    if old in s:
        tex.write_text(s.replace(old, "archived on Zenodo \\cite{boukri2026code}."))
    elif "\\cite{boukri2026code}" not in s:
        print("WARNING: availability sentence not found in the paper; add \\cite{boukri2026code} by hand")
    print("DOI", doi, "written to CITATION.cff, README.md, references.bib and the paper")


def newversion():
    """Open a private draft for a new version of the published record, without files.

    Zenodo copies the previous version's metadata and files into the draft. The copied
    files are removed here, the metadata is replaced from .zenodo.json with today's date,
    and the published version's state is kept under "previous"."""
    st = json.loads(STATE.read_text())
    if not st.get("published"):
        sys.exit("the current deposition is an unpublished draft: use update/upload instead")
    d = _call("POST", f"{API}/deposit/depositions/{st['id']}/actions/newversion")
    draft = _call("GET", d["links"]["latest_draft"])
    for f in draft.get("files", []):
        _call("DELETE", f"{API}/deposit/depositions/{draft['id']}/files/{f['id']}")
    import datetime
    md = _metadata()
    md["publication_date"] = datetime.date.today().isoformat()
    _call("PUT", f"{API}/deposit/depositions/{draft['id']}", json.dumps({"metadata": md}).encode())
    draft = _call("GET", f"{API}/deposit/depositions/{draft['id']}")
    prev = {k: st[k] for k in ("id", "doi", "record") if k in st}
    new = {"id": draft["id"], "doi": draft["metadata"]["prereserve_doi"]["doi"],
           "conceptrecid": st.get("conceptrecid"), "conceptdoi": st.get("conceptdoi"),
           "bucket": draft["links"]["bucket"], "html": draft["links"]["html"], "published": False,
           "version": VERSION, "previous": st.get("previous", []) + [prev]}
    STATE.write_text(json.dumps(new, indent=1) + "\n")
    print(f"new version {VERSION}: private draft {new['html']} | reserved DOI {new['doi']} |",
          len(draft.get("files", [])), "files left in the draft")


def upload(paths):
    st = json.loads(STATE.read_text())
    for p in map(pathlib.Path, paths):
        _call("PUT", f"{st['bucket']}/{p.name}", p.read_bytes(), "application/octet-stream")
        print("uploaded", p.name, p.stat().st_size, "bytes")


def publish():
    st = json.loads(STATE.read_text())
    d = _call("POST", f"{API}/deposit/depositions/{st['id']}/actions/publish")
    st.update(published=True, record=d["links"].get("record_html") or d["links"].get("html"),
              conceptdoi=d.get("conceptdoi"))
    STATE.write_text(json.dumps(st, indent=1) + "\n")
    print("published", st["doi"], "| concept DOI", st.get("conceptdoi"), "|", st["record"])


def discard():
    st = json.loads(STATE.read_text())
    if st.get("published"):
        sys.exit("already published: a published record cannot be deleted")
    _call("DELETE", f"{API}/deposit/depositions/{st['id']}")
    STATE.unlink()
    print("draft deleted; the reserved DOI was never registered")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "reserve":
        reserve()
    elif cmd == "apply":
        apply()
    elif cmd == "update":
        update()
    elif cmd == "newversion":
        newversion()
    elif cmd == "upload":
        upload(sys.argv[2:])
    elif cmd == "publish" and "--yes-publish" in sys.argv:
        publish()
    elif cmd == "discard":
        discard()
    else:
        sys.exit(__doc__)
