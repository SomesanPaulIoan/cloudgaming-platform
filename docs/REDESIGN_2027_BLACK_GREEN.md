# CloudGaming.ro · Black-green premium redesign

Date: 2026-12-09 UTC

Branch: `visual-premium-black-green-2027`

Baseline: `791d570`

## Baseline findings

The repository history does not contain a black-green storefront before the
2027 implementation. Snapshot `a5a2e30` uses a dark blue identity
(`#080b14`, `#a6caff`, `#75e2f4`). Commit `09f9f4a` replaced it with a dark
violet storefront (`#080a0f`, `#795bff`, `#a99aff`). The requested black-green
identity therefore uses the supplied RTX palette rather than reproducing the
literal historical colours.

Visual review of the 1440 and 390 px baseline found:

- the hero used a generic laptop mockup and a long, line-broken title;
- violet dominated navigation, CTAs, artwork, forms, pricing and status UI;
- the catalogue began below a full-height hero and showed a technical
  “catalogue is updating” panel when no commercially qualified game existed;
- the page repeated its benefit story across six bento cards, a device section
  and another CTA;
- pricing was visually separated from the performance story and the mobile
  page was 13,905 px tall;
- registration and login inherited the same violet identity;
- headline hierarchy and spacing were strong, but the hero’s generic hardware
  treatment did not communicate the actual RTX experience quickly enough.

Baseline evidence is in
[`evidence/visual-redesign-2027/before`](evidence/visual-redesign-2027/before).

## Final direction

The final palette is deliberately narrow:

| Role | Colour |
|---|---|
| Background | `#080808` |
| Surface | `#111111` |
| RTX green | `#76B900` |
| Action neon | `#A3FF12` |
| Primary text | `#F5F5F5` |
| Secondary text | neutral grey |

Green is reserved for action, live status, focus and one performance accent.
The remaining interface is neutral black, graphite and white. Error states keep
their conventional red/amber colours. The Romanian flag keeps its correct
blue-yellow-red colours.

The homepage now follows this shorter sequence:

1. minimalist sticky header;
2. cinematic hero with the requested title and original in-repository artwork;
3. qualified catalogue or a neutral authenticated-library entry state;
4. a three-step operating flow;
5. RTX 1440p benchmark presentation with distinct GPU models;
6. one compact advantages list;
7. four standard packages, the live Founder Pack counter and free-hour offer;
8. six-question FAQ;
9. final CTA and footer.

No latency promise is made. The 2560×1440 / approximately 60 FPS statement is
limited to dynamic graphical benchmarks and accompanied by a controlled-test
caveat.

The catalogue query remains `state='READY' AND commercial_authorized`. The
fallback no longer describes an infrastructure problem and never renders an
unqualified title as available.

The same `brand-2027.css` layer is loaded after the existing account, library,
booking, pricing and lifecycle styles. Commercial actions, Founder Pack APIs,
registration fields, email/phone collection and approval flows remain driven by
their existing backend.

## Visual iterations

| Iteration | Change | Finding from screenshots |
|---|---|---|
| 1 | Rebuilt the hero, catalogue, performance, pricing and FAQ; recoloured the original image in RTX green | Strong first fold; mobile pricing was still too tall and the auth hero retained the old violet image |
| 2 | Converted mobile pricing into a horizontal snap carousel; aligned auth artwork and copy with the hero | Mobile page dropped by roughly 1,000 px; residual purple RGB values were still visible in the Founder surface |
| 3 | Removed remaining violet/blue RGB values, regenerated favicon and social artwork, ran the final four-viewport audit | No document overflow, console errors or legacy violet tokens; signup form and mobile navigation remain intact |

Final evidence is in
[`evidence/visual-redesign-2027/after`](evidence/visual-redesign-2027/after).
The machine-readable measurements are in both `report.json` files.

## Responsive result

| Viewport | Baseline height | Final height | Horizontal overflow | Console errors |
|---|---:|---:|---:|---:|
| 1920×1080 | 9,858 px | 7,065 px | 0 | 0 |
| 1440×1000 | 9,542 px | 6,809 px | 0 | 0 |
| 820×1180 | 10,288 px | 8,574 px | 0 | 0 |
| 390×844 | 13,905 px | 8,708 px | 0 | 0 |

Playwright captures include fold/full-page screenshots for every viewport,
catalogue, performance, pricing, FAQ, desktop login, mobile login and desktop
registration.

## Verification

Run the visual audit:

```sh
NODE_PATH=/path/to/node_modules \
CG_VISUAL_BASE_URL=http://127.0.0.1:8891 \
CG_VISUAL_LABEL=after \
node scripts/visual-audit-2027.cjs
```

The script checks HTTP status, document overflow, console/page errors, the
primary CTA colour and all requested viewports. It does not treat a clean
console as sufficient on its own; the captured images are the visual evidence.

Additional automated checks:

- targeted WCAG 2.1 A/AA axe scan on `/` at 1440 and 390 px, `/conectare` at
  390 px and `/creeaza-cont` at 1440 px: zero violations;
- mobile navigation opened and closed successfully;
- FAQ disclosure interaction passed;
- all page images have an explicit `alt` attribute, including empty `alt` for
  decorative media;
- every tested route returned HTTP 200;
- source/unit regression subset: 32 tests passed, 18 integration tests skipped
  because their dedicated PostgreSQL URLs were not provided in this process.

The complete Python discovery suite ran 256 tests with 84 skips. Four
pre-existing environment-dependent tests failed; the same four fail at
baseline `791d570`:

- one expects an approved ISO checksum;
- one expects enough free physical space for VM overlays;
- one has an ISO checksum-message assertion mismatch;
- one encountered an unexpected GPU state after VFIO cleanup.

None of those tests imports or exercises the changed storefront files.

## Rollback

The complete pre-redesign source is commit `791d570`. No migration, commerce,
streaming, scheduler, VM, GPU or mining file is changed by this branch.

For application rollback:

```sh
git switch cloudgaming-v2
git reset --hard 791d570
systemctl --user restart private-cloud-gaming-public.service
```

The hard reset above is a deployment rollback command, not part of normal
development. It should only be used after confirming that no later changes
need to be preserved.
