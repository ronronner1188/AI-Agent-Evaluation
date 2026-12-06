"""Offline local-browser PDF export and render QA. No model or project API clients."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
OUT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"tmp/final_pdf_renderer"))
import pymupdf
import json,subprocess,time
from PIL import Image,ImageDraw,ImageFont
def main():
    docs=json.loads((OUT/"content.json").read_text(encoding="utf-8"))
    browser=Path("C:/Program Files/Google/Chrome/Application/chrome.exe")
    qa=ROOT/"tmp/final_materials_qa";qa.mkdir(parents=True,exist_ok=True)
    profile=qa/"chrome_profile"
    results=[]
    for doc in docs:
        source=OUT/(doc["filename"]+".html")
        target=OUT/(doc["filename"]+".pdf")
        args=[str(browser),"--headless=new","--disable-gpu","--no-first-run",
              "--disable-background-networking","--disable-extensions","--disable-sync",
              "--disable-component-update","--no-pdf-header-footer",
              "--user-data-dir="+str(profile/doc["filename"]),"--print-to-pdf="+str(target),source.as_uri()]
        started=time.time()
        completed=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=50,
                                 creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        (qa/(doc["filename"]+"_browser.log")).write_bytes(completed.stderr)
        deadline=time.monotonic()+25
        last_size=-1
        while time.monotonic()<deadline:
            if target.exists() and target.stat().st_mtime>=started-1:
                size=target.stat().st_size
                if size>5000 and size==last_size:
                    break
                last_size=size
            time.sleep(.3)
        assert target.exists() and target.stat().st_mtime>=started-1 and target.read_bytes().startswith(b"%PDF-"),"PDF export failed"
        pdf=pymupdf.open(target)
        texts=[];pages=[];outside=[]
        for number,page in enumerate(pdf):
            text=page.get_text();texts.append(text)
            for block in page.get_text("blocks"):
                if block[0]<-1 or block[1]<-1 or block[2]>page.rect.width+1 or block[3]>page.rect.height+1:
                    outside.append({"page":number+1,"bbox":list(block[:4])})
            image=qa/(doc["filename"]+f"_page_{number+1:02}.png")
            page.get_pixmap(matrix=pymupdf.Matrix(1.35,1.35),alpha=False).save(image)
            pages.append(image)
        combined="".join(texts)
        normalized=lambda s:"".join(s.split())
        assert normalized(doc["title"]) in normalized(combined),"Missing searchable Chinese title"
        for section in doc["sections"]:
            assert normalized(section["title"]) in normalized(combined),"Section missing in PDF: "+section["title"]
        assert not outside,"Text outside PDF page"
        (qa/(doc["filename"]+"_extracted.txt")).write_text("\n".join(texts),encoding="utf-8")
        # Layout overview only; individual page PNGs remain available for full-size inspection.
        for offset in range(0,len(pages),4):
            selected=pages[offset:offset+4]
            thumb_w,thumb_h=560,800
            sheet=Image.new("RGB",(thumb_w*2,thumb_h*2),"#d8d8d8")
            draw=ImageDraw.Draw(sheet)
            for j,path in enumerate(selected):
                im=Image.open(path);im.thumbnail((thumb_w-20,thumb_h-35))
                x=(j%2)*thumb_w+10;y=(j//2)*thumb_h+25
                sheet.paste(im,(x,y));draw.text((x,y-19),f'{doc["filename"]} / page {offset+j+1}',fill="black")
            sheet.save(qa/(doc["filename"]+f"_contact_{offset//4+1}.png"))
        results.append({"file":target.name,"pages":len(pdf),"searchable_chars":len(combined),
                        "sections_present":True,"text_outside_page":outside,"rendered_pages":[str(p) for p in pages]})
        print(doc["filename"],"PDF pages:",len(pdf),flush=True)
        pdf.close()
    (OUT/"pdf_qa.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf-8")
    print("PDF exports and automated checks complete. Page images:",qa,flush=True)
    

if __name__=="__main__":
    main()
