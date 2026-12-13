"""Optional local renderer on a Windows machine with PowerPoint and pywin32."""
from pathlib import Path
import sys
from win32com.client import DispatchEx

if __name__ == "__main__":
    _, mode, file, folder = sys.argv
    app = DispatchEx("PowerPoint.Application")
    security = app.AutomationSecurity
    deck = None
    try:
        app.AutomationSecurity = 3
        deck = app.Presentations.Open(file, -1, 0, 0)
        height = round(1600 * deck.PageSetup.SlideHeight / deck.PageSetup.SlideWidth)
        for i in range(1, deck.Slides.Count + 1):
            deck.Slides.Item(i).Export(str(Path(folder) / f"slide-{i:03}.png"), "PNG", 1600, height)
        deck.SaveAs(str(Path(folder) / (Path(file).stem + ".pdf")), 32)
    finally:
        if deck is not None:
            deck.Close()
        try:
            app.AutomationSecurity = security
            if not app.Presentations.Count:
                app.Quit()
        except Exception:
            pass
