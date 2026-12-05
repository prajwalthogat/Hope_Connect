window.initMysuruMap = function (containerId, options = {}) {
  const el = document.getElementById(containerId);
  if (!el || typeof L === "undefined") return null;

  const centerLat = options.centerLat || 12.2958;
  const centerLng = options.centerLng || 76.6394;
  const zoom = options.zoom || 12;

  const map = L.map(containerId, { scrollWheelZoom: false }).setView([centerLat, centerLng], zoom);

  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: "&copy; OpenStreetMap contributors | HopeConnect Mysuru",
    maxZoom: 18,
  }).addTo(map);

  const markerIcon = (color = "#087E8B") =>
    L.divIcon({
      className: "hc-map-pin",
      html: `<div style="width:16px;height:16px;border-radius:50%;background:${color};border:3px solid #fff;box-shadow:0 0 0 4px rgba(0,191,166,0.28);"></div>`,
      iconSize: [16, 16],
      iconAnchor: [8, 8],
    });

  if (options.showMysuruLaunchCircle) {
    L.circle([12.3051, 76.6394], {
      color: "#00BFA6",
      fillColor: "#72E6C5",
      fillOpacity: 0.12,
      radius: 9000,
    }).addTo(map).bindPopup("<strong>HopeConnect Mysuru Launch Zone</strong><br>Active Mysuru Neighbourhoods");
  }

  if (Array.isArray(options.localities)) {
    options.localities.forEach((loc) => {
      L.marker([loc.latitude, loc.longitude], { icon: markerIcon("#087E8B") })
        .addTo(map)
        .bindPopup(`<strong>${loc.name}</strong><br>${loc.city} (${loc.pincode || ""})`);
    });
  }

  if (Array.isArray(options.donations)) {
    options.donations.forEach((d) => {
      if (!d.latitude || !d.longitude) return;
      const distLine = d.distance_km !== null && d.distance_km !== undefined ? `<br><span class="text-muted">${d.distance_km} km away</span>` : "";
      L.marker([d.latitude, d.longitude], { icon: markerIcon("#00BFA6") })
        .addTo(map)
        .bindPopup(
          `<div style="min-width:170px">
            <span style="font-size:11px;font-weight:700;color:#087E8B;">${d.category}</span><br>
            <strong>${d.title}</strong><br>
            <small>${d.quantity} &bull; ${d.locality}</small>${distLine}<br>
            <a href="/donations/${d.id}" style="color:#087E8B;font-weight:600;">View Details &rarr;</a>
          </div>`
        );
    });
  }

  return map;
};
