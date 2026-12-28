"""Windows user-scoped DPAPI storage. Never fall back to plaintext."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import tempfile


def crypt(data, decrypt=False):
    if os.name != 'nt':
        raise ValueError('Guardar la clave requiere la protección de Windows.')

    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]

    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    library = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    function = library.CryptUnprotectData if decrypt else library.CryptProtectData
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob),
                         ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    function.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    # UI_FORBIDDEN only: LOCAL_MACHINE is deliberately absent, so scope is this user.
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ValueError('Windows no pudo proteger o leer la clave guardada.')
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        if target.data:
            ctypes.memset(target.data, 0, target.size)
            kernel.LocalFree(target.data)


def load(path):
    path = Path(path)
    if not path.exists():
        return None
    try:
        with path.open('rb') as file:
            encrypted = file.read(65537)
        if not encrypted or len(encrypted) > 65536:
            raise ValueError()
        return json.loads(crypt(encrypted, decrypt=True).decode('utf-8'))
    except Exception:
        raise ValueError('No se pudo leer la clave guardada. Volvé a cargarla o borrala desde Configurar IA.') from None


def save(path, payload):
    temporary = None
    try:
        path = Path(path)
        encrypted = crypt(json.dumps(payload).encode('utf-8'))
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.gemini-', suffix='.tmp', delete=False) as file:
            temporary = Path(file.name)
            file.write(encrypted)
        temporary.replace(path)
    except Exception:
        raise ValueError('No se pudo guardar la clave con Windows. La configuración anterior se conserva.') from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def forget(path):
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        raise ValueError('No se pudo borrar la clave guardada. Revisá los permisos de la carpeta datos.') from None
