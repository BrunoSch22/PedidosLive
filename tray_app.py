"""Small Windows notification-area host for the existing local server."""
import json
import threading
import urllib.request
import webbrowser


def existing_app(url):
    try:
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url+'/api/config',timeout=2) as response:
            data=json.load(response)
        return isinstance(data,dict) and isinstance(data.get('token'),str) and isinstance(data.get('catalog'),str)
    except Exception:
        return False


def icon_image():
    from PIL import Image, ImageDraw
    image=Image.new('RGBA',(64,64),(0,0,0,0))
    draw=ImageDraw.Draw(image)
    draw.rounded_rectangle((2,2,62,62),radius=14,fill='#181d19',outline='#b6d986',width=2)
    draw.line([(27,43),(27,19),(47,15),(47,39)],fill='#d3eea0',width=5)
    draw.line([(27,21),(47,17)],fill='#d3eea0',width=5)
    draw.ellipse((14,37,29,49),fill='#d3eea0')
    draw.ellipse((34,33,49,45),fill='#d3eea0')
    return image


def run(server,url):
    import pystray
    stopped=threading.Event()
    worker=threading.Thread(target=server.serve_forever,name='PedidosLive-HTTP',daemon=True)

    def open_panel(icon,item):
        webbrowser.open(url)

    def close_app(icon,item):
        def close():
            server.shutdown()
            stopped.set()
            icon.stop()
        threading.Thread(target=close,name='PedidosLive-close',daemon=True).start()

    icon=pystray.Icon('PedidosLive',icon_image(),'Pedidos LIVE',menu=pystray.Menu(
        pystray.MenuItem('Abrir panel',open_panel,default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem('Cerrar Pedidos LIVE',close_app)))

    def watch(icon):
        icon.visible=True
        while not stopped.wait(.5):
            if not worker.is_alive():
                icon.stop()
                return

    worker.start()
    try:
        icon.run(setup=watch)
    finally:
        stopped.set()
        if worker.is_alive():server.shutdown()
        worker.join(timeout=3)


def show_error():
    import ctypes
    ctypes.windll.user32.MessageBoxW(None,
        'No se pudo iniciar Pedidos LIVE. Probá Instalar-conexion.bat y volvé a abrir Iniciar.bat.\n'
        'Si persiste, el detalle está en datos/app.log.',
        'Pedidos LIVE',0x10)
