# Intuition CAD licence — DRAFT

> **2026-12-09:** Written for the Mac app, which was removed on 2026-12-08 (`MCP_ONLY.md`): the product is now the local MCP server and this checkout's Python, and it talks to no model provider. Re-read every clause that says "the app" before using it.

**This is a draft, not legal advice, and it is not in force.** It was written to
be read by the owner and then by a lawyer in the owner's country before it is
shown to anyone as terms. Square brackets are blanks only the owner can fill.

## Choices this draft makes (change any of them)

1. **Free of charge, including for commercial use.** Anyone may use the app for
   any lawful purpose at no cost. Say so if you want personal use only.
2. **No redistribution.** People may not re-upload or re-host the app. They get
   it from your page. (This is the main way "closed source" is protected: the
   Python code inside the app can be read, so the protection is this licence,
   not secrecy.)
3. **People own what they make.** Parts, files and exports are theirs.
4. **Bring your own key.** The person pays their model provider and follows
   its terms.
5. **FreeCAD carve-out.** FreeCAD inside the app is LGPL. The licence must not
   forbid replacing it or reverse engineering *that component* to debug a
   replacement (LGPL-2.1 section 6; CAD_BACKEND.md section 2b rule 6). Clause 6
   below does this. Remove nothing from it without advice.
6. **No telemetry claim is made.** The app talks to the model provider the person
   chose, to web pages its research step fetches, and to GitHub if the person
   uses the Git page. Check the data clause against the app before publishing it.
7. **Governing law, your name and a contact address are blank.**

---

# Intuition CAD End User Licence Agreement

Version: draft. Licensor: **[YOUR NAME OR COMPANY]** ("we").

By installing or using Intuition CAD (the "Software") you agree to these terms.
If you do not agree, do not use it.

## 1. What you get

We grant you a free, non-exclusive, non-transferable, revocable licence to
install and use the Software on Macs you own or control, for any lawful purpose,
including commercial work.

## 2. What you may not do

You may not, except as clause 6 or the law allows:

- copy, host, upload or redistribute the Software, or a modified version of it,
  other than to make a backup for your own use;
- sell, rent, lease or sublicense it;
- reverse engineer, decompile or extract source code from it;
- remove or change notices in it;
- use it to build a competing product that reuses its code or prompts.

## 3. Your designs

You own the designs, files and exports you create with the Software, and we claim
no rights in them. The Software is a tool; you are responsible for checking that a
part is correct and safe before you make or use it. A part the Software designs
may be wrong.

## 4. Model providers and your key

The Software sends your requests, and images and files you attach, to the model
provider you choose in Settings (Anthropic by default) using a key you supply. You
pay that provider; we do not. You are responsible for its terms, its charges and
what you send it. Keys you enter are stored on your Mac, in a file only you can
read, and are not sent to us.

## 5. Your data

[CHECK AGAINST THE APP BEFORE PUBLISHING.] The Software keeps your designs,
settings and logs on your Mac. It is designed not to send them to us. It does
send your requests to your chosen model provider (clause 4), fetches web pages
when you ask it to research something, and uses GitHub if you use the Git page.

## 6. Third-party software

The Software includes components that are not ours and are licensed to you under
their own terms, which this agreement does not change:

- **FreeCAD**, in `Contents/Resources/kernel`, under the GNU Lesser General Public
  Licence, version 2 or later. Its source is available from the FreeCAD project
  (<https://github.com/FreeCAD/FreeCAD>). You may replace it with another FreeCAD
  build, and nothing in this agreement stops you modifying that component or
  reverse engineering it to debug your modifications.
- **Python** and the Python packages shipped with the Software, under their own
  licences (listed in `THIRD_PARTY_NOTICES.md` and each package's `dist-info`).

Where a third-party licence gives you a right, that licence wins over this one for
that component.

## 7. Updates and changes

We may change the Software or these terms, and may stop offering the Software.
Using it after a change means you accept the change. Your right to keep using
a version you already have is not taken away by us stopping to offer it.

## 8. No warranty

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED,
INCLUDING MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NON-INFRINGEMENT.
It is early software and will sometimes get things wrong. [A LAWYER MUST CHECK
THIS CLAUSE AGAINST THE LAW WHERE YOU LIVE; SOME PLACES DO NOT ALLOW THESE
EXCLUSIONS.]

## 9. Limit of liability

To the most the law allows, we are not liable for indirect or consequential loss,
lost profit or data, or for the cost of a part made from a design the Software
produced, and our total liability for anything arising from the Software is
limited to [AMOUNT, e.g. the amount you paid us, which is zero]. [A LAWYER MUST
CHECK THIS CLAUSE.]

## 10. Ending

You may stop at any time by deleting the Software. We may end your licence if you
break these terms. Clauses 2, 3, 6, 8, 9 and 11 survive.

## 11. General

These terms are governed by the laws of **[YOUR JURISDICTION]**, and its courts
have jurisdiction, except where the law of where you live gives you a right to
bring a claim elsewhere. If a clause is unenforceable the rest stands. These are
the whole agreement between us about the Software. Contact: **[YOUR EMAIL]**.

The names "Intuition CAD" and its mark are ours. Other names and marks (Anthropic,
Claude, FreeCAD, Autodesk, Fusion, Apple, macOS, GitHub and others) belong to
their owners, and no endorsement by them is implied.
