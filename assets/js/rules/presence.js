/* Physical presence over five years, for the AtlasDays day calendar
   (assets/js/day-calendar.js): the permanent-residence and citizenship tests
   that need a number of days in one country before a date.

   Each article embeds it set to its own program (data-cal-preset settings):
     country      the one country the stays are in (CA, US, NZ)
     need         the days to reach (730, 1095, 913)
     before       true when the five years end the day before the date
                  (Canadian citizenship: the eligibility period runs to the
                  day before you sign)
     perYear      a minimum in each of the five 12-month years counted back
                  from the date (New Zealand: 240), on top of `need`
     note         English label for exported stays (read by the importer)

   Every day counts in full, as in the app's presets. Canada's half-day credit
   for time before permanent residence is not modelled; the article explains
   it. With `perYear` (New Zealand: 240 in each year) the card keeps one bar,
   "Target reached" needs the total and every year, and the five years are
   listed under the application date with their days against 240, a short
   year in orange. Moving the date moves all five, which shows where a split
   absence falls. Each row is labelled with its years ("2025–26"); the
   caption names the boundary once ("each from 7 Oct to 6 Oct").

   Any day a stay touches counts, arrival and departure included: the rules
   either count any part of a day (Canada PR, New Zealand) or subtract only
   whole days abroad (Canadian citizenship, US naturalization), which is the
   same count seen from the other side. Overlapping stays count once.

   The card reads like the app's tracker card set to "Reach target": days
   present against the need, "N days needed" until "Target reached". */
(function () {
  "use strict";

  function dateSetting(c, key, fallback) {
    var iso = c.settings[key];
    if (!iso) return fallback;
    var p = iso.split("-").map(Number);
    var n = c.D.fromParts(p[0], p[1], p[2]);
    return n === null ? fallback : n;
  }
  function window5(c) {
    var on = dateSetting(c, "checkOn", c.today), end = c.settings.before ? on - 1 : on;
    // For a period before an application, shift its exclusive boundary first.
    // Shifting the preceding day can add a leap day outside that period.
    var from = c.settings.before ? c.D.shiftYears(on, -5) : c.D.shiftYears(end, -5) + 1;
    return { on: on, from: from, to: end };
  }
  function presentDays(trips) {
    var set = new Set();
    trips.forEach(function (t) { for (var d = t.start; d <= t.end; d++) set.add(d); });
    return set;
  }
  function count(set, from, to) {
    var n = 0;
    set.forEach(function (d) { if (d >= from && d <= to) n++; });
    return n;
  }

  window.AtlasDaysRules = window.AtlasDaysRules || {};
  window.AtlasDaysRules.presence = {
    travelDaysCount: true,
    singleDayTrips: true,
    quietHint: true,
    fixedRange: true,

    countries: function (all, preset) { return preset && preset.country ? [preset.country] : all; },

    range: function (c) { var w = window5(c); return { from: w.from, to: w.to }; },

    tripLabel: function (t, c) { return c.text("tripDays", { n: t.end - t.start + 1 }); },

    evaluate: function (trips, c) {
      var w = window5(c), set = presentDays(trips), need = +c.settings.need || 1095;
      var days = count(set, w.from, w.to);
      var perYear = +c.settings.perYear || 0;
      // With yearly rows the caption names the years' boundary once, so each
      // row shows only its years. An abbreviated month ends in its own dot in
      // some languages ("6. Okt."), so a doubled final dot is collapsed.
      var caption = perYear ? c.text("yearsCaption", { from: c.dayMonth(w.from), to: c.dayMonth(w.to) }).replace(/\.\.$/, ".") : c.text("checkOnCaption");
      var controls = [
        { type: "date", key: "checkOn", icon: "calendar", label: c.text("checkOn"), caption: caption, value: c.D.iso(w.on), display: c.dateRange(w.on, w.on), moveCalendar: true }
      ];
      var needed = need - days;
      // Adjacent anniversary boundaries partition the full period without
      // skipping or duplicating a leap day between yearly rows.
      var short = false;
      if (perYear) {
        for (var k = 1; k <= 5; k++) {
          var to = c.settings.before ? c.D.shiftYears(w.on, -(k - 1)) - 1 : c.D.shiftYears(w.to, -(k - 1));
          var from = c.settings.before ? c.D.shiftYears(w.on, -k) : c.D.shiftYears(w.to, -k) + 1;
          var n = count(set, from, to);
          if (n < perYear) short = true;   // the pill, once the total is there
          var years = c.yearSpan(c.D.parts(from).y, c.D.parts(to).y);   // 2025–26
          controls.push({ type: "value", key: "year" + k, label: years, value: n + " / " + perYear,
                          tone: n < perYear && trips.length ? "warning" : undefined });
        }
      }
      var status = needed > 0 ? c.text("needed", { n: needed }) : short ? c.text("yearShortStatus") : c.text("reachedTarget");
      return {
        controls: controls,
        // The bar is the total, as on the app's card; the pill says a year is short.
        meter: { title: c.text("title"), flag: c.settings.country, label: c.dateRange(w.from, w.to), days: days, limit: need, tone: c.tone(days, need, true) },
        statusText: status,
        statusTone: short && needed <= 0 ? "warning" : undefined,
        lines: []
      };
    },

    // The embed's preset, when the app offers one for its programme.
    trackerOffer: function (trips, c) { return c.offer; },

    exportRows: function (trips, c) {
      return trips.map(function (t) {
        return { country: t.country || c.settings.country, start: t.start, end: t.end, notes: c.settings.note || "Presence calculator" };
      });
    },

    strings: {
      hintStart: "Tap a day to add a stay.",
      hintEnd: "Tap the other end of the stay.",
      hintSelected: "Drag either end of the stay to change its dates, or delete it below.",
      inTrip: "present",
      pending: "start of a new stay",
      empty: "No stays yet.",
      deleteTrip: "Delete stay",
      title: "Days present",
      checkOn: "Count up to",
      checkOnCaption: "The five years up to this date. Pick the date you plan to apply.",
      tripDays: { one: "{n} day", other: "{n} days" },
      needed: { one: "{n} day needed", other: "{n} days needed" },
      reachedTarget: "Target reached",
      yearShortStatus: "A year is short",
      yearsCaption: "The five years before this date count, each from {from} to {to}.",
      fileName: "atlasdays-presence-stays.csv"
    }
  };
})();
