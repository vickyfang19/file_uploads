import os
import uuid
import time
import threading
from flask import Flask, request, jsonify, send_from_directory, render_template
import sqlite3

# 获取当前文件的绝对路径目录
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# 初始化 Flask 应用
app = Flask(__name__, 
            template_folder=os.path.join(BASE_DIR, 'templates'),
            static_folder=os.path.join(BASE_DIR, 'static'))
# 设置上传文件夹为当前目录下的 uploads
app.config['UPLOAD_FOLDER'] = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uploads')
# 限制最大上传大小为 500MB
app.config['MAX_CONTENT_LENGTH'] = 500 * 1024 * 1024

# 确保上传目录存在
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

# 数据库文件名
DATABASE = 'file_share.db'

def get_db_connection():
    """获取数据库连接"""
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """初始化数据库表"""
    conn = get_db_connection()
    c = conn.cursor()
    # 文件元数据表
    c.execute('''CREATE TABLE IF NOT EXISTS files
                 (id TEXT PRIMARY KEY, original_name TEXT, path TEXT, upload_time REAL, ip TEXT)''')
    # 上传日志表 (用于限制次数)
    c.execute('''CREATE TABLE IF NOT EXISTS upload_logs
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, ip TEXT, upload_time REAL)''')
    conn.commit()
    conn.close()

# 启动时初始化数据库
init_db()

def cleanup_expired_files():
    """后台线程：清理超过24小时的文件"""
    while True:
        try:
            conn = get_db_connection()
            c = conn.cursor()
            # 计算24小时前的时间戳
            expiry_time = time.time() - (24 * 3600)
            
            # 查找过期文件
            c.execute("SELECT id, path FROM files WHERE upload_time < ?", (expiry_time,))
            expired_files = c.fetchall()
            
            for file_id, path in expired_files:
                # 删除物理文件
                if os.path.exists(path):
                    try:
                        os.remove(path)
                    except Exception as e:
                        print(f"Failed to delete file {path}: {e}")
                
                # 删除数据库记录
                c.execute("DELETE FROM files WHERE id = ?", (file_id,))
                # 同时清理该IP相关的旧日志以节省空间（可选，这里只清理文件表）
            
            conn.commit()
            conn.close()
        except Exception as e:
            print(f"Cleanup error: {e}")
        
        # 每3600秒（1小时）执行一次清理
        time.sleep(3600)

# 启动清理线程
cleaner_thread = threading.Thread(target=cleanup_expired_files, daemon=True)
cleaner_thread.start()

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return jsonify({'error': '没有选择文件'}), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': '文件名为空'}), 400
    
    # 获取用户IP
    user_ip = request.remote_addr
    
    conn = get_db_connection()
    c = conn.cursor()
    
    try:
        # 检查上传次数限制 (过去24小时内)
        now = time.time()
        one_day_ago = now - (24 * 3600)
        
        c.execute("SELECT COUNT(*) FROM upload_logs WHERE ip = ? AND upload_time > ?", (user_ip, one_day_ago))
        count = c.fetchone()[0]
        
        if count >= 30:
            return jsonify({'error': '今日上传次数已达上限 (30次)'}), 429
        
        # 生成唯一文件名，防止冲突和中文乱码问题
        ext = os.path.splitext(file.filename)[1]
        unique_filename = f"{uuid.uuid4().hex}{ext}"
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
        
        # 保存文件
        file.save(filepath)
        
        # 保存文件元数据
        c.execute("INSERT INTO files (id, original_name, path, upload_time, ip) VALUES (?, ?, ?, ?, ?)",
                  (unique_filename, file.filename, filepath, now, user_ip))
        
        # 记录上传日志
        c.execute("INSERT INTO upload_logs (ip, upload_time) VALUES (?, ?)", (user_ip, now))
        
        conn.commit()
        
        return jsonify({
            'message': '上传成功', 
            'file_id': unique_filename, 
            'filename': file.filename,
            'download_url': f'/download/{unique_filename}'
        }), 200
        
    except Exception as e:
        conn.rollback()
        return jsonify({'error': f'上传失败: {str(e)}'}), 500
    finally:
        conn.close()

@app.route('/download/<file_id>')
def download_file(file_id):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT original_name, path, upload_time FROM files WHERE id = ?", (file_id,))
    file_record = c.fetchone()
    conn.close()
    
    if not file_record:
        return jsonify({'error': '文件不存在或已过期'}), 404
    
    # 再次检查是否过期
    if time.time() - file_record['upload_time'] > (24 * 3600):
        # 如果过期了，尝试删除残留文件
        if os.path.exists(file_record['path']):
            try:
                os.remove(file_record['path'])
            except:
                pass
        return jsonify({'error': '文件已过期 (超过24小时)'}), 410
    
    directory = os.path.dirname(file_record['path'])
    filename = os.path.basename(file_record['path'])
    original_name = file_record['original_name']
    
    return send_from_directory(directory, filename, as_attachment=True, download_name=original_name)

if __name__ == '__main__':
    # host='0.0.0.0' 允许局域网访问，port=5000
    import os
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    template_path = os.path.join(BASE_DIR, 'templates', 'index.html')
    print(f"--- Debug Info ---")
    print(f"Base Dir: {BASE_DIR}")
    print(f"Template Path: {template_path}")
    print(f"Physical File Exists: {os.path.exists(template_path)}")
    
    # 2. 验证 Flask 模板加载器能看到什么
    try:
        # 尝试直接通过 Flask 的环境获取模板列表
        templates = app.jinja_env.list_templates()
        print(f"Flask sees these templates: {templates}")
        
        if 'index.html' not in templates:
            print("⚠️ WARNING: 'index.html' is NOT in Flask's template list!")
            print("Possible fix: Check folder name spelling ('templates') and restart completely.")
        else:
            print("✅ Flask successfully detected 'index.html'.")
            
    except Exception as e:
        print(f"Error checking templates: {e}")

    print("------------------")
    # host='0.0.0.0' 允许局域网访问，port=5000
    app.run(host='0.0.0.0', port=5000, debug=True)