(() => {
  const form = document.getElementById('checkin-form');
  if (!form) return;
  const button = document.getElementById('checkin-submit');
  const status = document.getElementById('location-status');
  const lat = form.elements.latitude;
  const lon = form.elements.longitude;
  const captured = form.elements.location_timestamp;
  let requestNumber = 0;
  let submitWithFreshLocation = false;

  function clearLocation() {
    lat.value = '';
    lon.value = '';
    captured.value = '';
    submitWithFreshLocation = false;
  }

  function invalidateLocation() {
    requestNumber += 1;
    clearLocation();
    button.disabled = false;
    status.textContent = 'Details changed. A new location check is needed when you submit.';
  }
  form.addEventListener('input', invalidateLocation);
  form.addEventListener('change', invalidateLocation);

  form.addEventListener('submit', event => {
    if (submitWithFreshLocation) {
      submitWithFreshLocation = false;
      return;
    }
    event.preventDefault();
    clearLocation();
    const thisRequest = ++requestNumber;
    if (!window.isSecureContext) {
      status.textContent = 'Location access is blocked on this page. Use a trusted HTTPS link (or localhost on the same device), then retry. Phone-on-LAN HTTP is not secure.';
      return;
    }
    if (!navigator.geolocation) {
      status.textContent = 'This browser does not provide location access. Ask the coordinator to use Manual entry.';
      return;
    }
    button.disabled = true;
    status.textContent = 'Requesting a fresh location… Allow the browser prompt and wait for the check to finish.';
    navigator.geolocation.getCurrentPosition(position => {
      if (thisRequest !== requestNumber) return;
      const latitude = position.coords.latitude;
      const longitude = position.coords.longitude;
      const timestamp = position.timestamp;
      const age = Date.now() - timestamp;
      if (!Number.isFinite(latitude) || !Number.isFinite(longitude)
          || latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180
          || !Number.isFinite(timestamp) || timestamp <= 0 || age > 60000 || age < -30000) {
        button.disabled = false;
        status.textContent = 'The browser returned invalid or stale location data. Retry, or ask the coordinator to use Manual entry.';
        return;
      }
      lat.value = String(latitude);
      lon.value = String(longitude);
      captured.value = String(timestamp);
      submitWithFreshLocation = true;
      status.textContent = 'Fresh location received; submitting now. Your precise position is checked but not saved.';
      button.disabled = false;
      form.requestSubmit(button);
    }, error => {
      if (thisRequest !== requestNumber) return;
      button.disabled = false;
      const messages = {
        1: 'Location permission was denied. Allow it in browser settings and retry, or ask the coordinator to use Manual entry.',
        2: 'The device could not determine its location. Check location services and retry, or ask the coordinator to use Manual entry.',
        3: 'The location request timed out. Retry with a better signal, or ask the coordinator to use Manual entry.'
      };
      status.textContent = messages[error.code] || 'Location is unavailable. Retry or ask the coordinator to use Manual entry.';
    }, { enableHighAccuracy: true, maximumAge: 0, timeout: 15000 });
  });
})();
