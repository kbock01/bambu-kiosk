from flask import Flask, render_template, jsonify, request
import bambulabs_api as bl
import os
import time
from config import Config
import threading
import logging
import base64
import sys
from io import BytesIO
import zipfile
import ipaddress
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

app = Flask(__name__)
app.config.from_object(Config)
SETTINGS_PATH = Path(__file__).with_name('printer-settings.json')
PRINTER_SETTING_KEYS = ('PRINTER_IP', 'PRINTER_SERIAL', 'PRINTER_ACCESS_CODE')
AMS_TRAYS_PER_UNIT = 4

def load_printer_settings():
    """Apply saved printer settings over environment defaults."""
    if SETTINGS_PATH.exists():
        with SETTINGS_PATH.open(encoding='utf-8') as settings_file:
            saved = json.load(settings_file)
        app.config.update({key: saved[key] for key in PRINTER_SETTING_KEYS})

def save_printer_settings(settings):
    """Atomically persist the selected printer settings."""
    temporary_path = None
    try:
        with NamedTemporaryFile('w', encoding='utf-8', dir=SETTINGS_PATH.parent,
                                prefix='.printer-settings-', suffix='.tmp',
                                delete=False) as settings_file:
            temporary_path = Path(settings_file.name)
            json.dump(settings, settings_file)
        os.replace(temporary_path, SETTINGS_PATH)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

load_printer_settings()

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Global printer instance
printer = None
printer_lock = threading.Lock()

@app.route('/api/settings', methods=['GET', 'POST'])
def printer_settings():
    """Read public connection details or save and reconnect to a printer."""
    global printer
    if request.method == 'GET':
        return jsonify({
            'printer_ip': app.config['PRINTER_IP'],
            'printer_serial': app.config['PRINTER_SERIAL'],
        })

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'Expected JSON settings'}), 400
    ip = data.get('printer_ip')
    serial = data.get('printer_serial')
    code = data.get('printer_access_code')
    if not isinstance(ip, str) or not isinstance(serial, str) or not isinstance(code, str):
        return jsonify({'error': 'All settings must be text'}), 400
    ip, serial, code = ip.strip(), serial.strip(), code.strip()
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        return jsonify({'error': 'Enter a valid printer IP address'}), 400
    if not re.fullmatch(r'[A-Za-z0-9]+', serial):
        return jsonify({'error': 'Enter a valid printer serial number'}), 400
    code = code or app.config['PRINTER_ACCESS_CODE']
    if not code:
        return jsonify({'error': 'Enter a printer access code'}), 400

    settings = {'PRINTER_IP': ip, 'PRINTER_SERIAL': serial,
                'PRINTER_ACCESS_CODE': code}
    with printer_lock:
        candidate = None
        try:
            candidate = bl.Printer(ip, code, serial, app.config['CAMERA_ENABLED'])
            candidate.connect()
            save_printer_settings(settings)
        except Exception:
            logger.exception('Unable to apply printer settings')
            if candidate is not None:
                try:
                    candidate.disconnect()
                except Exception:
                    logger.exception('Unable to disconnect failed printer connection')
            return jsonify({'error': 'Unable to save or connect to the printer'}), 500
        previous = printer
        app.config.update(settings)
        printer = candidate
        if previous is not None:
            try:
                previous.disconnect()
            except Exception:
                logger.exception('Unable to disconnect previous printer')
    return jsonify({'success': True})

def gcode_files_in_3mf(
        zipfile_path: str) -> list[str]:
    """
    Get the gcodefiles in the 3mf.

    Args:
        zipfile_path (str): location of the text file.

    Returns:
        list[str]: first gcode file, or None if not found
    """
    zf = zipfile.ZipFile(zipfile_path)

    nl = zf.namelist()
    print(nl)
    return [n for n in nl if n.endswith(".gcode") and n.startswith("Metadata/plate_")]  # noqa: E501

def get_printer():
    """Get or create printer instance"""
    global printer
    if printer is None:
        with printer_lock:
            if printer is None:
                printer = bl.Printer(
                    app.config['PRINTER_IP'],
                    app.config['PRINTER_ACCESS_CODE'],
                    app.config['PRINTER_SERIAL'],
                    app.config['CAMERA_ENABLED']
                )
                printer.connect()
                time.sleep(2)  # Allow connection to establish
    return printer

def get_available_files():
    """Get list of available print files"""
    files_dir = app.config['PRINT_FILES_DIR']
    if not os.path.exists(files_dir):
        os.makedirs(files_dir)
        return []

    files = []
    for filename in os.listdir(files_dir):
        ext = os.path.splitext(filename)[1].lower()

        if ext in app.config['ALLOWED_EXTENSIONS']:
            filepath = os.path.join(files_dir, filename)
            basename, _ = os.path.splitext(filename)

            # Parse basename: extract everything before "_Logo" and replace underscores with spaces
            if "_Logo" in basename:
                display_name = basename.split("_Logo")[0]
            else:
                display_name = basename
            display_name = display_name.replace("_", " ")

            with open(filepath, "rb") as image_file:
                encoded_string = base64.b64encode(image_file.read()).decode('utf-8')
                files.append({
                    'name': basename + ".3mf",
                    'display_name': display_name,
                    'image_data': encoded_string
                })

    return sorted(files, key=lambda x: x['name'])

def build_ams_slots(filament_trays):
    """Build four physical AMS positions without shifting gaps between trays."""
    ams_slots = {}
    tray_indices = {int(index) for index in filament_trays}
    index_offset = 1 if AMS_TRAYS_PER_UNIT in tray_indices and 0 not in tray_indices else 0
    for tray_index in range(AMS_TRAYS_PER_UNIT):
        tray = filament_trays.get(tray_index + index_offset)
        available = tray is not None and (
            tray.n is not None or
            bool(tray.tray_info_idx or tray.tray_type or tray.tray_color)
        )
        slot_number = tray_index + 1
        ams_slots[str(slot_number)] = {
            'index': tray_index,
            'available': available,
            'color': ("#" + tray.tray_color) if available and tray.tray_color else '#FFFFFF'
        }
    return ams_slots

@app.route('/')
def index():
    """Main kiosk interface"""
    # files = get_available_files()
    # return render_template('index.html',
    #                      files=files,
    #                      ams_slots=app.config['AMS_SLOTS'])
    """Main kiosk interface"""
    files = get_available_files()

    ams_slots = {
        slot_number: {
            'index': int(slot_number) - 1,
            'available': True,
            'color': slot_info['color']
        }
        for slot_number, slot_info in app.config['AMS_SLOTS'].items()
    }
    try:
        ams_hub = get_printer().ams_hub()
        filament_trays = ams_hub[0].filament_trays
        ams_slots = build_ams_slots(filament_trays)
    except Exception:
        logger.warning('Printer unavailable while rendering kiosk', exc_info=True)
    return render_template('index.html',
                         files=files,
                         ams_slots=ams_slots)

@app.route('/api/status')
def get_status():
    """Get printer status"""
    try:
        status = printer.get_state()
        nozzle_temp = printer.get_nozzle_temperature()
        time_remaining = printer.get_time()

        formatted_time_remaining = "{:02d} min.".format(time_remaining)
        light_state = printer.get_light_state()
        return jsonify({
            'success': True,
            'status': {'print_state': status, 'nozzle_temp': nozzle_temp,
                       'time_remaining': formatted_time_remaining, 'light_state': light_state}
        })
    except Exception as e:
        logger.error(f"Error getting status: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@app.route('/api/print', methods=['POST'])
def start_print():
    """Start a print job"""
    try:
        data = request.json
        filename = data.get('filename')
        ams_slot = data.get('ams_slot')
        basename, _ = os.path.splitext(filename)

        if not filename:
            return jsonify({
                'success': False,
                'error': 'No filename provided'
            }), 400

        # # Verify file exists
        # filepath = os.path.join(app.config['PRINT_FILES_DIR'], filename)
        # if not os.path.exists(filepath):
        #     return jsonify({
        #         'success': False,
        #         'error': 'File not found'
        #     }), 404

        # Start print job
        # Note: You'll need to check the actual API method for printing
        # This is a placeholder - adjust based on actual API capabilities
        logger.info(f"Starting print: {basename} with AMS slot: {ams_slot}")

        # gcode_location = next(
        #     (i for i in gcode_files_in_3mf(filepath)), None)

        # if gcode_location:
        #     with open(filepath, "rb") as file:
        #         io_file = BytesIO(file.read())
        #     result = printer.upload_file(io_file, filename)
        #     if "226" not in result:
        #         print("Error Uploading File to Printer", file=sys.stdout)

        #     else:
        #         print("Done Uploading/Sending Start Print Command", file=sys.stdout)
        #         printer.start_print(filename, 1)
        #         print("Start Print Command Sent", file=sys.stdout)
        # else:
        #     print("No gcode file found in 3mf", file=sys.stdout)

        # The actual print command will depend on the API
        printer.start_print(os.path.basename(filename), 1, True, [ams_slot, -1, -1, -1, -1])

        return jsonify({
            'success': True,
            'message': f'Print started: {basename}'
        })

    except Exception as e:
        logger.error(f"Error starting print: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@app.route('/api/light/<action>')
def control_light(action):
    """Control printer light"""
    try:
        if action == 'on':
            printer.turn_light_on()
        elif action == 'off':
            printer.turn_light_off()
        else:
            return jsonify({
                'success': False,
                'error': 'Invalid action'
            }), 400

        return jsonify({
            'success': True,
            'action': action
        })

    except Exception as e:
        logger.error(f"Error controlling light: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@app.route('/api/cancel', methods=['POST'])
def cancel_print():
    """Cancel current print job"""
    try:
        printer.stop_print()

        return jsonify({
            'success': True,
            'message': 'Print cancelled'
        })

    except Exception as e:
        logger.error(f"Error cancelling print: {e}")
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
