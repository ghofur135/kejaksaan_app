import pandas as pd
import io
from werkzeug.utils import secure_filename
import os
from datetime import datetime
import re

def allowed_file(filename):
    """Check if uploaded file has allowed extension"""
    ALLOWED_EXTENSIONS = {'csv', 'xlsx', 'xls'}
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def _extract_or_normalize_date(value):
    """Extract and normalize YYYY-MM-DD, DD-MM-YYYY, or DD/MM/YYYY date strings to YYYY-MM-DD."""
    if not value:
        return None
    text = str(value).strip()

    for fmt in ['%Y-%m-%d', '%Y/%m/%d', '%d-%m-%Y', '%d/%m/%Y', '%m/%d/%Y']:
        try:
            return datetime.strptime(text, fmt).strftime('%Y-%m-%d')
        except ValueError:
            continue

    ymd_match = re.search(r'(?:^|[\s,;:])(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?=\s|$)', text)
    if ymd_match:
        year, month, day = ymd_match.groups()
        try:
            return datetime(int(year), int(month), int(day)).strftime('%Y-%m-%d')
        except ValueError:
            pass

    dmy_match = re.search(r'(?:^|[\s,;:])(\d{1,2})[-/](\d{1,2})[-/](\d{4})(?=\s|$)', text)
    if dmy_match:
        day, month, year = dmy_match.groups()
        try:
            return datetime(int(year), int(month), int(day)).strftime('%Y-%m-%d')
        except ValueError:
            pass

    return None


def process_import_file(file, tahapan_penanganan=None):
    """Process uploaded file and return data for preview"""
    try:
        filename = secure_filename(file.filename)
        file_ext = filename.rsplit('.', 1)[1].lower()
        
        # Read file based on extension
        if file_ext == 'csv':
            df = pd.read_csv(file)
        elif file_ext in ['xlsx', 'xls']:
            df = pd.read_excel(file)
        else:
            raise ValueError("Unsupported file format")
        
        # Convert DataFrame to list of dictionaries for easier handling
        data = df.to_dict('records')
        
        # Clean and standardize column names
        standardized_data = []
        for i, row in enumerate(data):
            # Create standardized row with expected columns
            std_row = {
                'ROW_INDEX': i,
                'NO': '',
                'PERIODE': '',
                'TANGGAL': '',
                'JENIS_PERKARA_ORIGINAL': '',
                'PASAL': '',  # NEW: Dedicated field for pasal
                'KETERANGAN': '',
                'TAHAPAN_PENANGANAN': tahapan_penanganan or 'PRA PENUNTUTAN',
                'IDENTITAS_TERSANGKA': '',
                'JAKSA_PENUNTUT_UMUM': ''
            }
            
            # Handle Tindak_Pidana_Didakwakan for jenis perkara analysis
            tindak_pidana = ''
            # Variable to collect No_Tanggal_Register_Perkara for KETERANGAN
            no_tanggal_register = ''
            # Variable to store pasal value
            pasal_value = ''

            for key, value in row.items():
                # Clean key names (remove spaces, convert to uppercase)
                clean_key = str(key).strip().upper()
                clean_value = str(value).strip() if pd.notna(value) else ''
                
                # Map common column variations to standard names
                if any(keyword in clean_key for keyword in ['NO', 'NOMOR', 'NUMBER']) and 'REGISTER' not in clean_key:
                    # Only use simple number, not the full register format
                    if clean_value.isdigit():
                        std_row['NO'] = clean_value
                    else:
                        std_row['NO'] = str(i + 1)
                elif 'PERIODE' in clean_key:
                    std_row['PERIODE'] = clean_value
                elif any(keyword in clean_key for keyword in ['TANGGAL', 'DATE', 'TGL']) and 'REGISTER' not in clean_key:
                    std_row['TANGGAL'] = _extract_or_normalize_date(clean_value) or clean_value
                elif any(keyword in clean_key for keyword in ['JENIS', 'KATEGORI', 'TYPE']):
                    std_row['JENIS_PERKARA_ORIGINAL'] = clean_value
                elif 'TINDAK_PIDANA_DIDAKWAKAN' in clean_key:
                    # This is the main source for jenis perkara analysis AND pasal
                    tindak_pidana = clean_value
                    std_row['JENIS_PERKARA_ORIGINAL'] = clean_value
                    std_row['PASAL'] = clean_value  # Store pasal value
                    if std_row['KETERANGAN']:
                        std_row['KETERANGAN'] = f"Pasal: {clean_value} | {std_row['KETERANGAN']}"
                    else:
                        std_row['KETERANGAN'] = f"Pasal: {clean_value}"
                elif any(keyword in clean_key for keyword in ['KETERANGAN', 'DESCRIPTION', 'NOTE']):
                    std_row['KETERANGAN'] = clean_value
                # NEW: Handle dedicated PASAL column (not PASAL from KETERANGAN)
                elif 'PASAL' in clean_key and 'DISANGKAKAN' not in clean_key and 'KETERANGAN' not in clean_key:
                    pasal_value = clean_value
                    std_row['PASAL'] = clean_value
                # Handle specific format for penuntutan data
                elif 'NO_TANGGAL_REGISTER_PERKARA' in clean_key:
                    # Store original value for KETERANGAN
                    no_tanggal_register = clean_value

                    # Extract date from register format like "PDM-\n22/PRBAL/Enz.2/09/2025\n2025-09-01"
                    register_value = clean_value
                    found_date = None

                    # First, try to find YYYY-MM-DD, DD-MM-YYYY, or DD/MM/YYYY format
                    found_date = _extract_or_normalize_date(register_value)

                    # If not found, try to extract from register format like "Enz.2/09/2025" or "/09/2025"
                    if not found_date:
                        # Look for pattern like "/MM/YYYY" at the end
                        register_parts = register_value.split('/')
                        if len(register_parts) >= 2:
                            # Get the last two parts (should be MM and YYYY)
                            year_str = register_parts[-1].split()[0] if register_parts[-1] else ''
                            month_str = register_parts[-2] if len(register_parts) > 1 else ''

                            # Validate they look like numbers
                            if year_str.isdigit() and month_str.isdigit():
                                year = year_str if len(year_str) == 4 else str(2025)
                                month = month_str.zfill(2)
                                # Extract day from the register number if available
                                # Look for single digit after a slash before month, e.g., "/2/09/2025"
                                day_match = re.search(r'/(\d{1,2})/\d{2}/\d{4}', register_value)
                                if day_match:
                                    day = day_match.group(1).zfill(2)
                                else:
                                    day = '01'
                                found_date = f"{year}-{month}-{day}"

                    if found_date:
                        std_row['TANGGAL'] = found_date
                    else:
                        # Fallback to current date if parsing fails
                        std_row['TANGGAL'] = datetime.now().strftime('%Y-%m-%d')
                elif 'IDENTITAS_TERSANGKA' in clean_key:
                    # Store suspect identity in separate field
                    std_row['IDENTITAS_TERSANGKA'] = clean_value
                elif 'JAKSA_PENUNTUT_UMUM' in clean_key:
                    # Store prosecutor information in separate field
                    std_row['JAKSA_PENUNTUT_UMUM'] = clean_value
            
            # Use tindak pidana for jenis perkara suggestion if available
            if tindak_pidana and not std_row['JENIS_PERKARA_ORIGINAL']:
                std_row['JENIS_PERKARA_ORIGINAL'] = tindak_pidana

            # Set KETERANGAN from No_Tanggal_Register_Perkara if available
            if no_tanggal_register:
                std_row['KETERANGAN'] = no_tanggal_register

            # If no explicit NO, use row index + 1
            if not std_row['NO']:
                std_row['NO'] = str(i + 1)
            
            # If no explicit PERIODE, default to 1
            if not std_row['PERIODE']:
                std_row['PERIODE'] = '1'
            
            # If no explicit TANGGAL, use current date
            if not std_row['TANGGAL']:
                std_row['TANGGAL'] = datetime.now().strftime('%Y-%m-%d')
            
            standardized_data.append(std_row)
        
        return {
            'success': True,
            'data': standardized_data,
            'total_rows': len(standardized_data),
            'columns': list(df.columns) if not df.empty else []
        }
        
    except Exception as e:
        return {
            'success': False,
            'error': str(e),
            'data': [],
            'total_rows': 0,
            'columns': []
        }

def get_jenis_perkara_suggestions(original_text):
    """Suggest jenis perkara based on original text"""
    if not original_text:
        return "PERKARA LAINNYA"
    
    text = str(original_text).upper()
    
    # Mapping suggestions based on keywords
    mappings = {
        'NARKOBA': ['NARKOBA', 'NARKOTIKA', 'DRUGS', 'SABU', 'GANJA', 'UU NO. 35 TAHUN 2009', 'UU NO.35 TAHUN 2009', 'PASAL 112', 'PASAL 114', 'PASAL 119', 'PASAL 117', 'PASAL 120', 'PASAL 127'],
        'PERKARA ANAK': ['ANAK', 'JUVENILE', 'MINOR', 'REMAJA', 'UU NO. 23 TAHUN 2002', 'UU NO.23 TAHUN 2002'],
        'KESUSILAAN': ['KESUSILAAN', 'SUSILA', 'MORAL', 'CABUL', 'PERKOSAAN', 'PASAL 289', 'PASAL 81'],
        'JUDI': ['JUDI', 'GAMBLING', 'TOGEL', 'TARUHAN'],
        'KDRT': ['KDRT', 'KEKERASAN DALAM RUMAH TANGGA', 'DOMESTIC VIOLENCE'],
        'OHARDA': ['OHARDA', 'ORANG HILANG', 'HARTA BENDA', 'PASAL 372', 'PASAL 378', 'PASAL 362', 'PASAL 363'],
        'PERKARA LAINNYA': ['KUHP', 'PASAL 351', 'UU NO. 36 TAHUN 2009', 'UU NO.36 TAHUN 2009', 'PASAL 196', 'UU NO. 17 TAHUN 2016', 'UU NO.17 TAHUN 2016'],
    }
    
    for category, keywords in mappings.items():
        for keyword in keywords:
            if keyword in text:
                return category
    
    return "PERKARA LAINNYA"

def prepare_import_data(import_data, jenis_perkara_mapping):
    """Prepare data for database insertion with selected jenis perkara"""
    prepared_data = []
    
    for i, row in enumerate(import_data):
        # Get selected jenis perkara from mapping
        selected_jenis_perkara = jenis_perkara_mapping.get(str(i), "PERKARA LAINNYA")
        
        # Format tanggal
        tanggal = row.get('TANGGAL', '')
        if tanggal:
            try:
                # Try to parse various date formats
                if isinstance(tanggal, str):
                    # Try common date formats
                    for fmt in ['%Y-%m-%d', '%Y/%m/%d', '%d/%m/%Y', '%d-%m-%Y', '%m/%d/%Y']:
                        try:
                            parsed_date = datetime.strptime(tanggal, fmt)
                            tanggal = parsed_date.strftime('%Y-%m-%d')
                            break
                        except ValueError:
                            continue
                elif hasattr(tanggal, 'date'):  # pandas datetime
                    tanggal = tanggal.strftime('%Y-%m-%d')
            except:
                tanggal = datetime.now().strftime('%Y-%m-%d')
        else:
            tanggal = datetime.now().strftime('%Y-%m-%d')
        
        prepared_row = {
            'NO': str(row.get('NO', '')),
            'PERIODE': str(row.get('PERIODE', '')),
            'TANGGAL': tanggal,
            'JENIS PERKARA': selected_jenis_perkara,
            'TAHAPAN_PENANGANAN': row.get('TAHAPAN_PENANGANAN', 'PRA PENUNTUTAN'),
            'PASAL': str(row.get('PASAL', '')),  # NEW: Include pasal field
            'IDENTITAS_TERSANGKA': str(row.get('IDENTITAS_TERSANGKA', '')),
            'KETERANGAN': str(row.get('KETERANGAN', ''))
        }

        prepared_data.append(prepared_row)
    
    return prepared_data