(() => {
  const host = window.location.hostname;
  const staticMode = (host !== "localhost" && host !== "127.0.0.1") || new URLSearchParams(window.location.search).has("static");

  if (!staticMode) return;

  const originalFetch = window.fetch.bind(window);
  let neighborhoodData;
  let isochroneData;
  let routeData;

  async function loadData() {
    if (!neighborhoodData) {
      const [n, i, r] = await Promise.all([
        originalFetch("data/nyc_nta_base.geojson"),
        originalFetch("data/isochrone_5min.geojson"),
        originalFetch("data/routes_scenarios.json")
      ]);

      if (!n.ok || !i.ok || !r.ok) {
        throw new Error("Could not load exported static data.");
      }

      [neighborhoodData, isochroneData, routeData] =
        await Promise.all([n.json(), i.json(), r.json()]);
    }
  }

  function reply(data) {
    return Promise.resolve(new Response(JSON.stringify(data), {
      status: 200,
      headers: {"Content-Type": "application/json"}
    }));
  }

  window.fetch = async function(input, options) {
    const url = new URL(
      typeof input === "string" ? input : input.url,
      window.location.href
    );

    if (!url.pathname.includes("/api/")) {
      return originalFetch(input, options);
    }

    try {
      await loadData();

      if (url.pathname.endsWith("/api/health")) {
        return reply({
          status: "ok",
          database: "static data",
          postgis: "Client-side JavaScript and exported GeoJSON"
        });
      }

      if (url.pathname.endsWith("/api/score")) {
        const params = url.searchParams;
        const method = params.get("method") || "wlc";
        const wt = Number(params.get("w_transit") || 0.34);
        const wa = Number(params.get("w_ada") || 0.33);
        const wp = Number(params.get("w_parks") || 0.33);
        const minimum = Number(params.get("min_score") || 0);

        const rows = neighborhoodData.features.map(feature => {
          const p = feature.properties;
          const factors = [
            Number(p.f_transit),
            Number(p.f_ada),
            Number(p.f_parks)
          ];

          const score = method === "fuzzy_and"
            ? Math.min(...factors)
            : wt * factors[0] + wa * factors[1] + wp * factors[2];

          return {
            ...p,
            sdss_score: score,
            geometry: feature.geometry
          };
        }).filter(row => row.sdss_score >= minimum);

        const boroughGroups = {};
        rows.forEach(row => {
          if (!boroughGroups[row.borough]) {
            boroughGroups[row.borough] = [];
          }
          boroughGroups[row.borough].push(row);
        });

        Object.values(boroughGroups).forEach(group => {
          group.sort((a, b) => b.sdss_score - a.sdss_score);
          group.forEach((row, index) => {
            row.boro_rank = index + 1;
          });
        });

        return reply({count: rows.length, results: rows});
      }

      if (url.pathname.endsWith("/api/isochrone")) {
        return reply({
          count: isochroneData.features.length,
          results: isochroneData.features.map(feature => ({
            geometry: feature.geometry
          }))
        });
      }

      if (url.pathname.endsWith("/api/route")) {
        const closed = url.searchParams.get("close_lexington") === "true";
        const scenario = closed ? "lexington_closed" : "normal";
        const selected = routeData.scenarios[scenario];

        return reply({
          count: selected.count,
          results: selected.features.map(feature => ({
            ...feature.properties,
            geometry: feature.geometry
          }))
        });
      }

      return reply({error: "Unknown API endpoint"});
    } catch (error) {
      return Promise.resolve(new Response(
        JSON.stringify({error: error.message}),
        {status: 500, headers: {"Content-Type": "application/json"}}
      ));
    }
  };

  console.log("Static GitHub Pages mode enabled.");
})();
