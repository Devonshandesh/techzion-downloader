import os
import uuid
import shutil
import threading
import time
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
import yt_dlp
import imageio_ffmpeg

app = Flask(__name__)
# Enable CORS for all routes so our frontend can access the API
CORS(app)

DOWNLOAD_DIR = 'downloads'
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

# We check if FFmpeg is installed to decide if we can merge high-quality video/audio
# and if we can extract proper MP3s.
# Using imageio-ffmpeg we have a guaranteed FFmpeg binary.
HAS_FFMPEG = True
FFMPEG_PATH = imageio_ffmpeg.get_ffmpeg_exe()

def cleanup_old_files():
    """ Runs in the background and deletes files older than 2 hours """
    while True:
        try:
            now = time.time()
            for filename in os.listdir(DOWNLOAD_DIR):
                filepath = os.path.join(DOWNLOAD_DIR, filename)
                if os.path.isfile(filepath):
                    if os.stat(filepath).st_mtime < now - 7200:
                        os.remove(filepath)
        except Exception:
            pass
        time.sleep(600)

threading.Thread(target=cleanup_old_files, daemon=True).start()

@app.route('/api/info', methods=['GET'])
def get_info():
    url = request.args.get('url')
    if not url:
        return jsonify({'error': 'URL is required'}), 400
        
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            # download=False means we just fetch the metadata
            info = ydl.extract_info(url, download=False)
            
        return jsonify({
            'title': info.get('title', 'Unknown Title'),
            'duration': info.get('duration', 0),
            'thumbnail': info.get('thumbnail', ''),
            'uploader': info.get('uploader', 'Unknown'),
            'id': info.get('id', '')
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/download', methods=['GET'])
def download():
    url = request.args.get('url')
    fmt = request.args.get('format', 'mp4') # 'mp4' or 'mp3'
    quality = request.args.get('quality', '720')
    
    if not url:
        return "URL is required", 400
        
    file_id = str(uuid.uuid4())
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'ffmpeg_location': FFMPEG_PATH,
    }
    
    if fmt == 'mp3':
        if HAS_FFMPEG:
            ydl_opts['format'] = 'bestaudio/best'
            ydl_opts['outtmpl'] = os.path.join(DOWNLOAD_DIR, f'{file_id}.%(ext)s')
            ydl_opts['postprocessors'] = [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': quality if quality in ['320', '256', '128', '64'] else '192',
            }]
            ext = 'mp3'
        else:
            # Fallback to m4a if no ffmpeg since standard mp3 format needs conversion
            ydl_opts['format'] = 'bestaudio[ext=m4a]/bestaudio'
            ydl_opts['outtmpl'] = os.path.join(DOWNLOAD_DIR, f'{file_id}.%(ext)s')
            ext = 'm4a'
    else:
        # MP4
        if HAS_FFMPEG:
            ydl_opts['format'] = f'bestvideo[ext=mp4][height<={quality}]+bestaudio[ext=m4a]/best[ext=mp4][height<={quality}]/best'
            ydl_opts['merge_output_format'] = 'mp4'
        else:
            # Without ffmpeg, we must grab pre-merged formats
            ydl_opts['format'] = f'best[ext=mp4][height<={quality}]/best[ext=mp4]/best'
        ydl_opts['outtmpl'] = os.path.join(DOWNLOAD_DIR, f'{file_id}.%(ext)s')
        ext = 'mp4'
        
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            downloaded_file = ydl.prepare_filename(info)
            
            # If extracted as MP3, yt-dlp prepare_filename might point to the original extension before extraction
            if fmt == 'mp3' and HAS_FFMPEG:
                downloaded_file = os.path.splitext(downloaded_file)[0] + '.mp3'
            elif not HAS_FFMPEG and fmt == 'mp3':
                # Grab the actual extension if it's not m4a
                file_ext = os.path.splitext(downloaded_file)[1][1:]
                ext = file_ext if file_ext else ext
            
            # Provide a safe file name using the title of the video
            safe_title = "".join([c for c in info.get('title', 'video') if c.isalpha() or c.isdigit() or c==' ']).rstrip()
            if not safe_title:
                safe_title = "download"
                
            return send_file(downloaded_file, as_attachment=True, download_name=f"{safe_title}.{ext}")
            
    except Exception as e:
        return f"Error downloading video: {str(e)}", 500

if __name__ == '__main__':
    app.run(debug=True, port=5000)
