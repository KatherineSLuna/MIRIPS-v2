"""Keep tkinter discoverable when the bundled Python cannot initialize Tk at build time."""


def pre_find_module_path(_hook_api):
    # Tcl/Tk is collected explicitly by build_portable.ps1.
    return
