"""Candidate keyword windows for internal review, not complete article segmentation."""
import unicodedata as ud
import json, fitz, sys, hashlib
from pathlib import Path
def norm(value):
    return ''.join(c for c in ud.normalize('NFKC',value).lower() if c.isalnum() and c!='ـ').translate(str.maketrans('أإآٱةؤئى','ااااهويي'))
def find(words,term):
    q=norm(term)
    if not q:return
    offsets=[]
    text=[]
    for i,w in enumerate(words):
        token=norm(w[4])
        offsets.extend([i]*len(token))
        text.append(token)
    content=''.join(text)
    i=content.find(q)
    while i!=-1:
        yield words[offsets[i]:offsets[i+len(q)-1]+1]
        i=content.find(q,i+1)
def clip(path,cache,term,out):
    digest=hashlib.sha256(Path(path).read_bytes()).hexdigest()
    dest=Path(out)
    dest.mkdir(parents=True,exist_ok=True)
    with fitz.open(path) as doc:
        for i,page in enumerate(doc):
            data=json.loads((Path(cache)/digest/f'{i+1}.json').read_text())
            for layer in ('native','ocr'):
                for j,hit in enumerate(find(data[layer],term)):
                    box=fitz.Rect(hit[0][:4])
                    for w in hit:
                        box.include_rect(fitz.Rect(w[:4]))
                    area=(box+(-95,-100,95,130))&page.rect
                    annotations=[page.add_highlight_annot(fitz.Rect(w[:4])) for w in hit if w[2]>w[0] and w[3]>w[1]]
                    page.get_pixmap(dpi=180,clip=area).save(dest/f'p{i+1}-{layer}-{j}.png')
                    for a in annotations:page.delete_annot(a)
                    yield dict(page=i+1,layer=layer,box=list(box),snippet=' '.join(w[4] for w in hit))
if __name__=='__main__':
    for result in clip(*sys.argv[1:]):print(json.dumps(result,ensure_ascii=False))
