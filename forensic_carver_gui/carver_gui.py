"""PNG取证恢复图形界面。与forensic_carver.py放在同一目录运行。
Python 3.9+，使用标准库Tkinter，PNG预览需要Tk 8.6或以上。
"""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
from datetime import datetime
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


class CarverApp:
    def __init__(self, root):
        self.root = root
        root.title('PNG碎片文件恢复与取证记录')
        root.geometry('1120x780')
        self.events = queue.Queue()
        self.running = False
        self.output = None
        self.files = []
        self.photo = None
        self.image = tk.StringVar()
        self.parent = tk.StringVar(value=str(Path.home() / 'Documents'))
        self.mode = tk.StringVar(value='不限顺序双区段')
        self.options = {}
        self.modes = {'连续恢复': 'contiguous', '有序双区段': 'ordered',
                      '不限顺序双区段': 'unordered'}
        form = ttk.Frame(root, padding=12)
        form.pack(fill='x')
        form.columnconfigure(1, weight=1)
        for row, (label, variable, action) in enumerate([
                ('镜像文件', self.image, self.choose_image),
                ('输出父目录', self.parent, self.choose_output)]):
            ttk.Label(form, text=label).grid(row=row, column=0, padx=5, pady=5)
            ttk.Entry(form, textvariable=variable).grid(
                row=row, column=1, sticky='ew', padx=5)
            ttk.Button(form, text='选择', command=action).grid(row=row, column=2)
        ttk.Label(form, text='恢复模式').grid(row=2, column=0, pady=5)
        ttk.Combobox(form, textvariable=self.mode, values=list(self.modes),
                     state='readonly').grid(row=2, column=1, sticky='w', padx=5)
        settings = ttk.Frame(root, padding=(12, 0))
        settings.pack(fill='x')
        for column, (label, flag, value) in enumerate([
                ('块大小', '--block-size', '512'),
                ('文件块上限', '--max-file-blocks', '16'),
                ('候选预算', '--max-candidates', '200000'),
                ('镜像上限MiB', '--max-image-mib', '64')]):
            ttk.Label(settings, text=label).grid(row=0, column=column*2, padx=4)
            var = tk.StringVar(value=value)
            self.options[flag] = var
            ttk.Entry(settings, textvariable=var, width=10).grid(
                row=0, column=column*2+1, padx=4)
        controls = ttk.Frame(root, padding=12)
        controls.pack(fill='x')
        self.start_button = ttk.Button(controls, text='开始恢复', command=self.start)
        self.start_button.pack(side='left')
        ttk.Button(controls, text='打开结果目录', command=self.open_output).pack(
            side='left', padx=8)
        self.progress = ttk.Progressbar(controls, mode='indeterminate')
        self.progress.pack(side='left', fill='x', expand=True)
        self.status = tk.StringVar(value='就绪。每次恢复会创建独立结果子目录。')
        ttk.Label(root, textvariable=self.status, padding=(12, 0)).pack(anchor='w')
        panes = ttk.Panedwindow(root, orient='horizontal')
        panes.pack(fill='both', expand=True, padx=12, pady=10)
        left, right = ttk.Frame(panes), ttk.Frame(panes)
        panes.add(left, weight=1)
        panes.add(right, weight=2)
        self.tree = ttk.Treeview(left, columns=('name', 'size'), show='headings')
        self.tree.heading('name', text='恢复文件')
        self.tree.heading('size', text='字节数')
        self.tree.column('name', width=250)
        self.tree.column('size', width=70)
        scroll = ttk.Scrollbar(left, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.tree.pack(fill='both', expand=True)
        self.tree.bind('<<TreeviewSelect>>', self.select)
        self.preview = ttk.Label(right, text='选择恢复文件查看PNG预览', anchor='center')
        self.preview.pack(fill='both', expand=True)
        self.info = tk.Text(right, height=13, wrap='word', state='disabled')
        self.info.pack(fill='x')
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(100, self.poll)

    def choose_image(self):
        path = filedialog.askopenfilename(title='选择原始镜像',
            filetypes=[('镜像文件', '*.bin *.img *.dd *.raw'), ('所有文件', '*.*')])
        if path:
            self.image.set(path)

    def choose_output(self):
        path = filedialog.askdirectory(title='选择结果父目录')
        if path:
            self.parent.set(path)

    def set_info(self, text):
        self.info.configure(state='normal')
        self.info.delete('1.0', 'end')
        self.info.insert('1.0', text)
        self.info.configure(state='disabled')

    def start(self):
        if self.running:
            return
        try:
            script = Path(__file__).resolve().with_name('forensic_carver.py')
            source = Path(self.image.get()).expanduser().resolve()
            parent = Path(self.parent.get()).expanduser().resolve()
            if not self.image.get() or not source.is_file():
                raise ValueError('请选择有效镜像文件')
            if not parent.is_dir() or not script.is_file():
                raise ValueError('请选择有效输出目录，并确认核心脚本位于同一目录')
            args = []
            for flag, var in self.options.items():
                value = int(var.get())
                if value < 1:
                    raise ValueError('所有数值参数必须为正整数')
                args.extend([flag, str(value)])
            output = parent / ('recovery_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
            command = [sys.executable, str(script), 'carve', '--image', str(source),
                       '--out', str(output), '--mode', self.modes[self.mode.get()], *args]
        except (ValueError, OSError) as error:
            messagebox.showerror('参数错误', str(error))
            return
        self.running = True
        self.start_button.configure(state='disabled')
        self.status.set('正在搜索，请等待。进度条表示任务运行中。')
        self.progress.start(12)
        self.tree.delete(*self.tree.get_children())
        self.output = None
        self.files = []
        self.photo = None
        self.preview.configure(image='', text='正在恢复…')
        self.set_info('')
        threading.Thread(target=self.worker, args=(command, output), daemon=True).start()

    def worker(self, command, output):
        try:
            result = subprocess.run(command, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            manifest = output / 'manifest.json'
            if result.returncode in (0, 2, 3) and manifest.is_file():
                data = json.loads(manifest.read_text(encoding='utf-8'))
                self.events.put(('result', (output, data, result.returncode)))
            else:
                error = result.stderr.decode('utf-8', errors='replace')
                self.events.put(('error', error or f'子程序退出代码 {result.returncode}'))
        except Exception as error:
            self.events.put(('error', str(error)))

    def poll(self):
        try:
            kind, payload = self.events.get_nowait()
        except queue.Empty:
            self.root.after(100, self.poll)
            return
        self.running = False
        self.progress.stop()
        self.start_button.configure(state='normal')
        if kind == 'error':
            self.status.set('恢复失败')
            self.preview.configure(text='未生成可用结果')
            messagebox.showerror('恢复失败', payload)
        else:
            self.output, manifest, code = payload
            self.files = manifest['files']
            stats = manifest['statistics']
            condition = {0: '完成', 2: '候选预算耗尽，结果可能不完整',
                         3: '输入摘要发生变化，请核查源文件'}[code]
            self.status.set(f'{condition}；恢复{len(self.files)}个文件；'
                            f'验证{stats["validation_calls"]}次；'
                            f'搜索耗时{stats["elapsed_ms"]}毫秒')
            self.set_info(json.dumps(manifest, ensure_ascii=False, indent=2))
            self.preview.configure(text='选择文件查看预览' if self.files else '本次未找到通过验证的PNG')
            for index, item in enumerate(self.files):
                self.tree.insert('', 'end', iid=str(index),
                                 values=(item['filename'], item['size']))
            if self.files:
                self.tree.selection_set('0')
            if code:
                messagebox.showwarning('运行状态', condition)
        self.root.after(100, self.poll)

    def select(self, event=None):
        selection = self.tree.selection()
        if not selection or self.output is None:
            return
        item = self.files[int(selection[0])]
        self.set_info(json.dumps(item, ensure_ascii=False, indent=2))
        try:
            photo = tk.PhotoImage(file=str(self.output / item['filename']))
            factor = max(1, (photo.width()+499)//500, (photo.height()+299)//300)
            if factor > 1:
                photo = photo.subsample(factor, factor)
            elif max(photo.width(), photo.height()) <= 64:
                photo = photo.zoom(4, 4)
            self.photo = photo
            self.preview.configure(image=self.photo, text='')
        except tk.TclError as error:
            self.preview.configure(image='', text=f'当前Tk无法预览该PNG：{error}')

    def open_output(self):
        if self.output is None:
            messagebox.showinfo('结果目录', '请先完成一次恢复')
            return
        if sys.platform == 'win32':
            os.startfile(str(self.output))
        elif sys.platform == 'darwin':
            subprocess.Popen(['open', str(self.output)])
        else:
            subprocess.Popen(['xdg-open', str(self.output)])

    def close(self):
        if self.running:
            messagebox.showinfo('任务运行中', '请等待恢复完成后关闭窗口。')
            return
        self.root.destroy()


if __name__ == '__main__':
    window = tk.Tk()
    CarverApp(window)
    window.mainloop()
