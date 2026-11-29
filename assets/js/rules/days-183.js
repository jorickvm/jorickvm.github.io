/* The generic 183-day rule for the AtlasDays day calendar (assets/js/day-calendar.js).

   Days present in one country in one year-long period, against 183. Any part
   of a day counts, so the day you arrive and the day you leave are both days
   in that country, and a travel day between two countries counts for both.

   The result box matches an app tracker:
     settings, above the card:
       [flag Country] [Stay under 183 days | Reach 183 days] [Calendar year | Tax year | Last 12 months] [2026 | from 6 Apr 2026]
     the card, as the app's tracker card:
       flag Country                                   [75 days remaining]
     6 Apr 2026 – 5 Apr 2027                                  108 / 183
     ======================-----------
     [75 days remaining]
   The country is the one being checked; new stays start with it. A calendar
   year comes with a year menu (next year back to five years ago), a tax year
   with a date field for its first day, the last 12 months with nothing more.
   The calendar shows that period only. The pill text and colours match the
   app's tracker card ("N days remaining", "At limit", "Over limit by N days";
   for a target, "N more days needed" and "Target reached" in green), as does
   the choice between a limit and a target ("Stay Below" / "Reach Target"),
   since some people want to become resident somewhere. */
(function () {
  "use strict";

  var LIMIT = 183;
  var STATES = "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split(" ");
  var stateNames = {};
  STATES.forEach(function (code) { stateNames["US-" + code] = "stateUS" + code; });

  function defaults(c) {
    var p = c.D.parts(c.today), aprilSixth = c.D.fromParts(p.y, 4, 6);
    return {
      goal: "stay",
      periodType: "calendar",
      year: String(p.y),
      // the UK tax year as the starting point: 6 April of the current one
      taxStart: c.D.iso(c.today >= aprilSixth ? aprilSixth : c.D.fromParts(p.y - 1, 4, 6))
    };
  }
  // A same-day stay in a country whose rule needs an overnight stay.
  function dayTrip(t, c) { return !!c.settings.overnight && t.country === c.settings.overnight && t.start === t.end; }
  function cyprusRule(c, country) { return c.settings.presence === "cyprus" && country === "CY"; }
  function cyprusDays(trips, b) {
    var elsewhere = trips.filter(function (t) { return t.country && t.country !== "CY"; });
    var raw = trips.filter(function (t) { return t.country === "CY" && t.end >= t.start; })
      .slice().sort(function (a, z) { return a.start - z.start || a.end - z.end; });
    var stays = [];
    raw.forEach(function (t) {
      var last = stays[stays.length - 1];
      var left = elsewhere.some(function (x) { return x.start <= t.start && x.end >= t.start; });
      if (last && (t.start < last.end || t.start === last.start || (t.start === last.end && !left))) {
        last.end = Math.max(last.end, t.end);
      } else stays.push({ start: t.start, end: t.end });
    });
    // Resolve border events before clipping stays to the counting period.
    var arrivals = new Set(stays.map(function (t) { return t.start; }));
    var returns = new Set(stays.filter(function (t) { return t.end > t.start && arrivals.has(t.end); })
      .map(function (t) { return t.end; }));
    var days = new Set();
    stays.forEach(function (t) {
      var last = t.start === t.end ? t.end : t.end - 1;
      for (var d = Math.max(t.start, b.from); d <= Math.min(last, b.to); d++) {
        if (!returns.has(d)) days.add(d);
      }
    });
    return days;
  }
  function setting(c, key) { return c.settings[key] || defaults(c)[key]; }
  function countUpTo(c) {
    var iso = c.settings.checkOn;
    if (!iso) return c.today;
    var p = iso.split("-").map(Number);
    return c.D.fromParts(p[0], p[1], p[2]) || c.today;
  }

  // The window as a link sets it up ("calendar", "rolling", "tax|04-01"), to
  // tell whether the visitor has since changed the linked country's rule.
  function windowKey(c) {
    var type = setting(c, "periodType");
    return type === "tax" ? type + "|" + setting(c, "taxStart").slice(5) : type;
  }

  function bounds(c) {
    var D = c.D, type = setting(c, "periodType");
    if (type === "rolling") { var on = countUpTo(c); return { from: D.shiftYears(on, -1) + 1, to: on }; }
    if (type === "tax") {
      var iso = setting(c, "taxStart").split("-").map(Number), from = D.fromParts(iso[0], iso[1], iso[2]);
      return { from: from, to: D.shiftYears(from, 1) - 1 };
    }
    var y = +setting(c, "year");
    return { from: D.fromParts(y, 1, 1), to: D.fromParts(y, 12, 31) };
  }

  // The numbers the card counts against. An embedded calculator knows its
  // country's exact threshold (residentAt: 184 for "more than 183", 183 for
  // "183 or more"); the generic page counts against 183, or the number typed
  // in, and a linked threshold applies to the linked country only. The meter
  // shows the number that matters for the goal, and the pill is that number
  // minus the days: the last safe day when staying below (182 under "183 or
  // more"), the day that makes you resident when reaching it.
  function majorityWindow(c, country) {
    var key = windowKey(c);
    return (country === "AU" && key === "tax|07-01") || (country === "IT" && key === "calendar");
  }
  function majorityRule(c, country) {
    var s = c.settings;
    if (!majorityWindow(c, country) || (s.linkedCountry && s.linkedCountry !== country)
        || (s.linkedWindow && s.linkedWindow !== windowKey(c))) return false;
    if (s.majorityOfYear !== undefined) return s.majorityOfYear === country;
    // Preserve the country rule in links that predate the explicit setting.
    return s.linkedCountry === country && +s.residentAt === LIMIT && (!s.limit || +s.limit === LIMIT);
  }
  function numbers(c, country) {
    var majority = majorityRule(c, country), b = majority ? bounds(c) : null;
    var base = majority ? Math.floor((b.to - b.from + 1) / 2) + 1 : +c.settings.limit || LIMIT;
    var limit = +c.settings.limitInput || base;
    var linkedResident = majority ? base : c.settings.linkedCountry && c.settings.linkedCountry !== country ? 0 : +c.settings.residentAt || 0;
    var residentAt = linkedResident ? linkedResident + (limit - base) : 0;
    var safe = residentAt ? residentAt - 1 : limit;
    return { base: base, limit: limit, residentAt: residentAt, safe: safe, shown: setting(c, "goal") === "reach" ? (residentAt || limit) : safe };
  }

  window.AtlasDaysRules = window.AtlasDaysRules || {};
  window.AtlasDaysRules.days183 = {
    travelDaysCount: true,
    singleDayTrips: true,
    fixedRange: true,
    quietHint: true,
    linkId: "183",
    placeNames: stateNames,
    standaloneStrings: { country: "jurisdiction", addCountry: "addJurisdiction", noMatch: "noJurisdictionMatch" },
    countries: function (all, preset) {
      return preset && preset.country ? all : all.concat(STATES.map(function (code) { return "US-" + code; }));
    },

    range: function (c) { return bounds(c); },

    // ?country=BG&period=calendar|tax|rolling&start=07-01&resident=184&goal=stay|reach
    // (&majority=1 for a period-length majority; &limit=182 for Malaysia): an
    // article's link opens the calculator set to its own rule. `start` is the
    // tax year's first day (the latest one not after today); `resident` is
    // the first day count that makes you resident (184 for "more than 183").
    fromQuery: function (q, c) {
      var code = (q.get("country") || "").toUpperCase();
      if (!/^(?:[A-Z]{2}|US-[A-Z]{2})$/.test(code) || c.allowed.indexOf(code) < 0) return null;
      var s = { country: code, linkedCountry: code };
      var goal = q.get("goal");
      if (goal === "stay" || goal === "reach") s.goal = goal;
      var period = q.get("period");
      if (period === "calendar" || period === "tax" || period === "rolling") s.periodType = period;
      var start = /^(\d\d)-(\d\d)$/.exec(q.get("start") || "");
      if (start && s.periodType === "tax") {
        var y = c.D.parts(c.today).y, from = c.D.fromParts(y, +start[1], +start[2]);
        if (from !== null && from > c.today) from = c.D.fromParts(y - 1, +start[1], +start[2]);
        if (from !== null) s.taxStart = c.D.iso(from);
      }
      var resident = Math.round(+q.get("resident"));
      if (resident >= 1 && resident <= 366) s.residentAt = resident;
      var limit = Math.round(+q.get("limit"));
      if (limit >= 1 && limit <= 366) s.limit = limit;
      if (q.get("majority") === "1") s.majorityOfYear = code;
      else if (q.get("majority") === "0") s.majorityOfYear = false;
      if (q.get("overnight") === "1") s.overnight = code;
      if (code === "CY") s.presence = "cyprus";
      s.linkedWindow = windowKey({ settings: s, D: c.D, today: c.today });
      return { settings: s, link: "183-" + code.toLowerCase() };
    },
    // The app's preset for the country's rule: an embed's own, or on this
    // page a linked country's, while the window and the number are still the
    // ones its article's link set up. Any other rule (a country the app has
    // no preset for, as Spain, or one the visitor made themselves) becomes the
    // app's custom tracker, counting what this calculator counts: the place,
    // the number the meter shows, days or nights, the window and the goal.
    trackerOffer: function (trips, c) {
      var s = c.settings, id = c.offer, type = setting(c, "periodType"), goal = setting(c, "goal"), n = numbers(c, s.country);
      if (!id && s.linkedCountry && s.linkedCountry === s.country && s.linkedWindow === windowKey(c)
          && (!s.limitInput || +s.limitInput === n.base)) id = c.offers[s.country];
      if ((id === "residence-australia" || id === "residence-italy")
          && (!majorityRule(c, s.country) || n.limit !== n.base)) id = "";
      if (id) {
        var p = id + ",goal:" + goal;
        // Carry the selected period's trigger rather than a creation-year default.
        if (majorityRule(c, s.country)) p += ",days:" + n.residentAt;
        if (type === "calendar") p += ",year:" + setting(c, "year");
        if (type === "tax") p += ",year:" + setting(c, "taxStart").slice(0, 4);
        return p;
      }
      // A generic custom tracker cannot express Cyprus's border-day exceptions.
      if (cyprusRule(c, s.country)) return "";
      if (!s.country) return "";
      var custom = "custom,place:" + s.country + ",days:" + numbers(c, s.country).shown + ",unit:" + (s.nights ? "nights" : "days");
      if (type === "calendar") custom += ",window:year,year:" + setting(c, "year");
      else if (type === "tax") custom += ",window:tax,start:" + setting(c, "taxStart");
      else custom += ",window:rolling,size:12m";
      return custom + ",goal:" + goal;
    },
    newTripCountry: function (c) { return c.settings.country || ""; },

    // A country that counts nights leaves out the day you leave; one that
    // counts only days with an overnight stay (Portugal: "qualquer dia [...]
    // que inclua dormida") counts a same-day visit as none.
    tripLabel: function (t, c) {
      if (cyprusRule(c, t.country)) return c.text("tripDays", {
        n: cyprusDays(c.trips || [t], { from: t.start, to: t.end }).size
      });
      if (dayTrip(t, c)) return c.text("tripDays", { n: 0 });
      return c.text("tripDays", { n: t.end - t.start + (c.settings.nights ? 0 : 1) });
    },

    evaluate: function (trips, c) {
      var b = bounds(c), byCountry = {};
      trips.forEach(function (t) {
        var code = t.country || "";
        if (cyprusRule(c, code)) return;
        if (dayTrip(t, c)) return;
        var last = c.settings.nights ? t.end - 1 : t.end;
        var places = /^US-[A-Z]{2}$/.test(code) ? [code, "US"] : [code];
        places.forEach(function (place) {
          for (var d = Math.max(t.start, b.from); d <= Math.min(last, b.to); d++) (byCountry[place] = byCountry[place] || new Set()).add(d);
        });
      });
      if (cyprusRule(c, "CY")) byCountry.CY = cyprusDays(trips, b);
      // Without a choice yet, check the country with the most days.
      if (!c.settings.country) {
        var top = Object.keys(byCountry).filter(Boolean).sort(function (x, z) { return byCountry[z].size - byCountry[x].size; })[0];
        if (top) c.settings.country = top;
      }
      var country = c.settings.country || "";
      // The day count, set as in the app's tracker editor and labelled "Days"
      // (the words for Limit and Target clash with Goal in several
      // languages). A typed number overrides the page's 183 or a linked
      // country's threshold, and that country's exact "resident from" day
      // moves with it. Embedded calculators lock it (calculator_preset).
      var n = numbers(c, country), limit = n.limit, residentAt = n.residentAt, safe = n.safe, shown = n.shown;
      var y = c.D.parts(c.today).y, years = [];
      for (var k = y + 1; k >= y - 5; k--) years.push({ value: String(k), label: String(k) });
      var type = setting(c, "periodType"), target = setting(c, "goal") === "reach";
      // The settings card, as the app's tracker editor: Goal (with its
      // residence captions), Window, then Year or Starts.
      var controls = [
        { key: "goal", icon: "target", label: c.text("goal"), value: setting(c, "goal"), options: [
          { value: "stay", label: c.text("goalStay"), detail: c.text("captionStay") },
          { value: "reach", label: c.text("goalReach"), detail: c.text("captionReach") }
        ] },
        { type: "number", key: "limitInput", icon: "number", label: c.text("days"), value: limit, min: 1, max: 366 },
        { key: "periodType", icon: "calendar", label: c.text("window"), value: type, moveCalendar: true, options: [
          { value: "calendar", label: c.text("periodCalendar") },
          { value: "tax", label: c.text("periodTax") },
          { value: "rolling", label: c.text("periodRolling") }
        ] }
      ];
      if (type === "calendar") controls.push({ key: "year", icon: "calendar", label: c.text("year"), value: setting(c, "year"), options: years, moveCalendar: true });
      if (type === "rolling") controls.push({ type: "date", key: "checkOn", icon: "calendar", label: c.text("checkOn"), caption: c.text("checkOnCaption"),
        value: c.D.iso(b.to), display: c.dateRange(b.to, b.to), moveCalendar: true });
      if (type === "tax") controls.push({ type: "date", key: "taxStart", icon: "starts", label: c.text("starts"), value: setting(c, "taxStart"),
        display: c.dateRange(b.from, b.from), moveCalendar: true });

      var days = country && byCountry[country] ? byCountry[country].size : 0;
      var loose = byCountry[""] ? byCountry[""].size : 0, lines = [];
      if (loose) lines.push(c.text("lineNoCountry", { n: loose }));
      var left = safe - days, needed = (residentAt || limit) - days;
      // The app's wording: a limit counts down to "At limit"; a target counts
      // the days still needed until "Target reached".
      var status = target
        ? (needed > 0 ? c.text("needed", { n: needed }) : c.text("reachedTarget"))
        : (left > 0 ? c.text("remaining", { n: left }) : left === 0 ? c.text("atLimit") : c.text("overBy", { n: -left }));
      return {
        controls: controls,
        meter: { countryKey: "country", title: c.text("country"), flag: country, label: c.dateRange(b.from, b.to), days: days, limit: shown, tone: target ? c.tone(days, residentAt || limit, true) : c.tone(days, safe, false) },
        statusText: status,
        lines: lines
      };
    },

    // Every stay with a country, past and planned.
    exportRows: function (trips) {
      return trips.filter(function (t) { return t.country; }).map(function (t) {
        return { country: t.country, start: t.start, end: t.end, notes: "183-day calculator" };
      });
    },

    strings: {
      days: "Days",
      hintStart: "Tap a day to add a stay.",
      hintEnd: "Tap the other end of the stay.",
      hintSelected: "Drag either end of the stay to change its dates, or delete it below.",
      inTrip: "in a country",
      pending: "start of a new stay",
      empty: "No stays yet.",
      deleteTrip: "Delete stay",
      country: "Country",
      addCountry: "Add country",
      noMatch: "No matching country",
      goal: "Goal",
      goalStay: "Stay below",
      goalReach: "Reach target",
      captionStay: "Track days against your limit.",
      captionReach: "Track days toward your target.",
      window: "Window",
      starts: "Starts",
      periodCalendar: "Calendar year",
      periodTax: "Tax year",
      periodRolling: "Last 12 months",
      year: "Year",
      tripDays: { one: "{n} day", other: "{n} days" },
      remaining: { one: "{n} day remaining", other: "{n} days remaining" },
      atLimit: "At limit",
      needed: { one: "{n} more day needed", other: "{n} more days needed" },
      reachedTarget: "Target reached",
      overBy: { one: "Over limit by {n} day", other: "Over limit by {n} days" },
      lineNoCountry: { one: "{n} day without a country", other: "{n} days without a country" },
      checkOn: "Count up to",
      checkOnCaption: "Your days in the 12 months up to this date. For a planned trip, pick its last day.",
      fileName: "atlasdays-stays.csv"
    }
  };
})();
