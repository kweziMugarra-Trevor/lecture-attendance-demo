(() => {
  const form = document.getElementById('room-form');
  if (!form) return;
  const choice = document.getElementById('room-choice');
  const name = document.getElementById('room-name');
  const capture = document.getElementById('capture-location');
  const status = document.getElementById('location-status');
  const consent = document.getElementById('confirm-location');
  const save = document.getElementById('save-room');
  const fields = ['latitude', 'longitude', 'accuracy', 'captured_at'].map(id => document.getElementById(`room-${id.replace('_', '-')}`));
  let captureRequestNumber = 0;
  function clearCapture(message) {
    captureRequestNumber += 1;
    capture.disabled = false;
    fields.forEach(field => { field.value = ''; });
    consent.checked = false;
    consent.disabled = true;
    save.disabled = true;
    status.textContent = message;
  }
  function setMode() {
    const option = choice.selectedOptions[0];
    if (choice.value) {
      name.value = option.dataset.roomName || '';
      name.readOnly = true;
      name.setAttribute('aria-readonly', 'true');
    } else {
      name.value = '';
      name.readOnly = false;
      name.removeAttribute('aria-readonly');
    }
    clearCapture('No location has been captured yet. Coordinates are not saved until you confirm below.');
  }
  choice.addEventListener('change', setMode);
  consent.addEventListener('change', () => { save.disabled = !consent.checked || !fields[0].value; });
  capture.addEventListener('click', () => {
    clearCapture('Requesting this browser’s location…');
    const thisRequest = ++captureRequestNumber;
    if (!window.isSecureContext) {
      status.textContent = 'Location access is blocked here: browsers require HTTPS or localhost. A phone-on-LAN HTTP page is not a secure context.';
      return;
    }
    if (!navigator.geolocation) {
      status.textContent = 'This browser does not provide geolocation. No room was saved.';
      return;
    }
    capture.disabled = true;
    navigator.geolocation.getCurrentPosition(position => {
      if (thisRequest !== captureRequestNumber) return;
      capture.disabled = false;
      const coords = position.coords;
      if (!Number.isFinite(coords.latitude) || !Number.isFinite(coords.longitude) || !Number.isFinite(coords.accuracy) || coords.accuracy <= 0) {
        status.textContent = 'The browser returned invalid coordinates or accuracy. Try again; nothing was saved.';
        return;
      }
      const capturedAt = new Date(position.timestamp).toISOString();
      fields[0].value = String(coords.latitude);
      fields[1].value = String(coords.longitude);
      fields[2].value = String(coords.accuracy);
      fields[3].value = capturedAt;
      status.textContent = `Review before saving — latitude ${coords.latitude.toFixed(6)}, longitude ${coords.longitude.toFixed(6)}; browser-reported accuracy ±${Math.round(coords.accuracy)} m; captured ${capturedAt}. This accuracy is not a guaranteed boundary.`;
      consent.disabled = false;
      save.disabled = true;
    }, error => {
      if (thisRequest !== captureRequestNumber) return;
      capture.disabled = false;
      const messages = {
        1: 'Location permission was denied. Allow it in browser settings and retry; nothing was saved.',
        2: 'The device could not determine its location. Check location services and retry; nothing was saved.',
        3: 'Location request timed out. Retry when the device has a better signal; nothing was saved.'
      };
      status.textContent = messages[error.code] || 'Could not obtain location. Retry; nothing was saved.';
    }, { enableHighAccuracy: true, maximumAge: 0, timeout: 15000 });
  });
  setMode();
})();
