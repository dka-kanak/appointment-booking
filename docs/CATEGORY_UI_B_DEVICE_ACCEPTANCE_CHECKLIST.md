# Stage Category-UI-B — Realme 11 Pro Manual Acceptance Checklist (text only)

Status: **PENDING separate approval.** Do not run device-side steps until approved.
Existing login session must be preserved: no logout, no OTP, no reinstall, no bookings.
Do not capture or upload screenshots/images to any AI model.

## Preconditions
- Device: Realme RMX3771 (Android 15), serial `adb-GI7HQCQGZH69ORX4-wmLuhi._adb-tls-connect._tcp`.
- App already logged in (mock OTP done earlier). Do not log out.
- Backend already reachable for the app.

## Checklist

### A. Home category UI
- [ ] A1. Home shows the category strip loaded from the backend (no hardcoded/sample names).
- [ ] A2. Cards show a centered generic icon + name; no clipping, no horizontal overflow.
- [ ] A3. With system font scale 1.5x, long category names wrap to 2 lines with ellipsis and no overflow error.
- [ ] A4. All categories beyond the first 20 are reachable by horizontal scroll (if >20 exist).
- [ ] A5. Tapping a category opens Explore with that category selected.

### B. Explore category drawer
- [ ] B1. A filter button is visible beside the main search field.
- [ ] B2. Tapping it opens a right-side drawer.
- [ ] B3. Drawer shows categories in a 2-column grid, icon centered above name; ~10 rows visible, rest scrolls inside.
- [ ] B4. Drawer has its own search field; typing filters categories only (main search text unchanged).
- [ ] B5. Selected category is highlighted; reopening drawer keeps the highlight.
- [ ] B6. "All categories" resets only the category; main search stays.
- [ ] B7. Changing main search keeps the selected category.

### C. Location selector UI
- [ ] C1. A compact location control is near the search area, showing "All locations" initially.
- [ ] C2. "Near me" button and the location control fit without consuming excessive screen space.

### D. Permission / GPS states (only if approved to trigger permission)
- [ ] D1. Tapping "Near me" with permission denied shows a denial message and app remains browsable.
- [ ] D2. If permission is permanently denied, message directs to pick a city manually.
- [ ] D3. If GPS is off, message says services are off and offers manual fallback.
- [ ] D4. If location times out, a timeout message appears.
- [ ] D5. No permission prompt appears at app startup or on ordinary browsing.

### E. Nearby results
- [ ] E1. With approved location permission and GPS on, "Near me" applies a 25 km default radius.
- [ ] E2. Results are ordered nearest first and show distance ("x.x km away").
- [ ] E3. Changing radius (5/10/25/50/100 km) re-queries and updates results.
- [ ] E4. No business without verified coordinates appears in GPS results.
- [ ] E5. Empty in-radius results show "No businesses found for this location."

### F. Manual location
- [ ] F1. Location control opens a sheet with a searchable city list from the backend (no hardcoded list).
- [ ] F2. Picking a city filters businesses to that city.
- [ ] F3. Clearing location returns to default browsing order.
- [ ] F4. A city with no eligible businesses shows an empty state (if such a city can be selected).

### G. Combined filters
- [ ] G1. Search + category + location apply together (e.g. search "bridal", category Makeup, nearby/location).
- [ ] G2. Clearing category keeps search and location.
- [ ] G3. Clearing search keeps category and location.
- [ ] G4. Clearing location keeps search and category.
- [ ] G5. Home → Explore keeps the selected category highlighted.
- [ ] G6. Business Detail per-business category chips are unchanged.

### H. Pagination
- [ ] H1. With active filters, "Load more" appends the next page without losing filters.