let selectedFile = null;
let selectedAmsSlot = null;
let statusInterval = null;
let startButtonClicked = false;
let runningTransitionOccurred = false;
let titleTapCount = 0;
let titleTapDeadline = 0;

// Initialize the application
document.addEventListener('DOMContentLoaded', function() {
    initializeEventListeners();
    startStatusPolling();
});

function initializeEventListeners() {
    // Five quick taps on the title reveal the maintenance dialog.
    document.querySelector('header h1').addEventListener('click', function() {
        const now = Date.now();
        if (now > titleTapDeadline) {
            titleTapCount = 1;
            titleTapDeadline = now + 3000;
        } else {
            titleTapCount += 1;
        }
        if (titleTapCount === 5) {
            titleTapCount = 0;
            openSettings();
        }
    });
    document.getElementById('settings-cancel').addEventListener('click', () => {
        document.getElementById('settings-dialog').close();
    });
    document.getElementById('settings-form').addEventListener('submit', saveSettings);

    // File selection
    document.querySelectorAll('.file-card').forEach(card => {
        card.addEventListener('click', function() {
            selectFile(this);
        });
    });

    // AMS slot selection
    document.querySelectorAll('.ams-slot:not(.unavailable)').forEach(slot => {
        slot.addEventListener('click', function() {
            selectAmsSlot(this);
        });
    });

    // Light toggle
    document.getElementById('light-toggle').addEventListener('click', toggleLight);

    // Print button
    document.getElementById('print-btn').addEventListener('click', startPrint);

    // Cancel selection button
    document.getElementById('cancel-selection-btn').addEventListener('click', cancelSelection);
}

async function openSettings() {
    const dialog = document.getElementById('settings-dialog');
    const error = document.getElementById('settings-error');
    error.hidden = true;
    document.getElementById('settings-code').value = '';
    dialog.showModal();
    try {
        const response = await fetch('/api/settings');
        if (!response.ok) throw new Error('Unable to load printer settings');
        const settings = await response.json();
        document.getElementById('settings-ip').value = settings.printer_ip;
        document.getElementById('settings-serial').value = settings.printer_serial;
    } catch (loadError) {
        error.textContent = loadError.message;
        error.hidden = false;
    }
}

async function saveSettings(event) {
    event.preventDefault();
    const error = document.getElementById('settings-error');
    const saveButton = document.getElementById('settings-save');
    error.hidden = true;
    saveButton.disabled = true;
    try {
        const response = await fetch('/api/settings', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                printer_ip: document.getElementById('settings-ip').value,
                printer_serial: document.getElementById('settings-serial').value,
                printer_access_code: document.getElementById('settings-code').value
            })
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'Unable to save printer settings');
        document.getElementById('settings-dialog').close();
        document.getElementById('settings-code').value = '';
        updateStatus();
    } catch (saveError) {
        error.textContent = saveError.message;
        error.hidden = false;
    } finally {
        saveButton.disabled = false;
    }
}

function selectFile(card) {
    // Remove previous selection
    document.querySelectorAll('.file-card').forEach(c => c.classList.remove('selected'));

    // Select new file
    card.classList.add('selected');
    selectedFile = card.dataset.filename;

    // Show AMS selection
    document.getElementById('ams-section').style.display = 'block';

    // Scroll to AMS section
    document.getElementById('ams-section').scrollIntoView({ behavior: 'smooth' });
}

function selectAmsSlot(slot) {
    // Remove previous selection
    document.querySelectorAll('.ams-slot').forEach(s => s.classList.remove('selected'));

    // Select new slot
    slot.classList.add('selected');
    selectedAmsSlot = slot.dataset.slotIndex;

    // Show action buttons
    document.getElementById('actions-section').style.display = 'block';

    // Scroll to actions
    document.getElementById('actions-section').scrollIntoView({ behavior: 'smooth' });
}

function cancelSelection() {
    selectedFile = null;
    selectedAmsSlot = null;

    document.querySelectorAll('.file-card').forEach(c => c.classList.remove('selected'));
    document.querySelectorAll('.ams-slot').forEach(s => s.classList.remove('selected'));

    document.getElementById('ams-section').style.display = 'none';
    document.getElementById('actions-section').style.display = 'none';
}

async function startPrint() {
    if (!selectedFile || !selectedAmsSlot) {
        alert('Please select a file and AMS slot');
        return;
    }

    try {
        const response = await fetch('/api/print', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                filename: selectedFile,
                ams_slot: Number(selectedAmsSlot)
            })
        });

        const data = await response.json();

        if (data.success) {
            // Show active print section
            document.getElementById('current-file').textContent = selectedFile;
            document.getElementById('current-slot').textContent =
                `Slot ${Number(selectedAmsSlot) + 1}`;
            document.getElementById('active-print-section').style.display = 'block';

            // Hide selection sections
            document.getElementById('files-section').style.display = 'none';
            document.getElementById('ams-section').style.display = 'none';
            document.getElementById('actions-section').style.display = 'none';
            startButtonClicked = true;

            cancelSelection();
        } else {
            showNotification('Error: ' + data.error, 'error');
        }
    } catch (error) {
        console.error('Error starting print:', error);
        showNotification('Failed to start print', 'error');
    }
}

async function toggleLight() {
    const currentState = document.getElementById('light-toggle').dataset.state || 'off';
    const newState = currentState === 'on' ? 'off' : 'on';

    try {
        const response = await fetch(`/api/light/${newState}`);
        const data = await response.json();

        if (data.success) {
            document.getElementById('light-toggle').dataset.state = newState;
            document.getElementById('light-toggle').textContent =
                newState === 'on' ? '💡 Light On' : '💡 Light Off';
        }
    } catch (error) {
        console.error('Error toggling light:', error);
    }
}

function startStatusPolling() {
    updateStatus();
    statusInterval = setInterval(updateStatus, 3000); // Update every 3 seconds
}

async function updateStatus() {
    try {
        const response = await fetch('/api/status');
        const data = await response.json();

        if (data.success) {
            document.getElementById('printer-status').textContent = 'Connected';

            // Update status fields based on API response
            if (data.status) {
                if (!runningTransitionOccurred && data.status.print_state === 'RUNNING')
                {
                    runningTransitionOccurred = true;
                }

                if (startButtonClicked && runningTransitionOccurred && data.status.print_state === 'FINISH')
                {
                    runningTransitionOccurred = false;
                    startButtonClicked = false;
                    document.getElementById('time_remaining').textContent = '-';
                    document.getElementById('files-section').style.display = 'block';
                    document.getElementById('active-print-section').style.display = 'none';
                    cancelSelection();
                }
                document.getElementById('state').textContent =
                    data.status.print_state || 'Unknown';
                document.getElementById('temperature').textContent =
                    data.status.nozzle_temp ? `${data.status.nozzle_temp}°C` : '-';
                document.getElementById('time_remaining').textContent =
                    data.status.time_remaining ? data.status.time_remaining : '-';
                document.getElementById('light-toggle').dataset.state = data.status.light_state;
                document.getElementById('light-toggle').textContent =
                    data.status.light_state === 'on' ? '💡 Light On' : '💡 Light Off';
            }
        } else {
            document.getElementById('printer-status').textContent = 'Error';
        }
    } catch (error) {
        console.error('Error fetching status:', error);
        document.getElementById('printer-status').textContent = 'Disconnected';
    }
}

function showNotification(message, type) {
    // Simple notification - you can enhance this with a library
    alert(message);
}

// Cleanup on page unload
window.addEventListener('beforeunload', function() {
    if (statusInterval) {
        clearInterval(statusInterval);
    }
});
