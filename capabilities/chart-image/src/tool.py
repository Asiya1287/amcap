def run(filename, labels, values):
    import re
    from pathlib import Path
    from PIL import Image, ImageDraw
    filename = re.sub(r'\.png$', '', str(filename).strip(), flags=re.IGNORECASE)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', filename): raise ValueError('invalid filename')
    if not values or len(values) != len(labels) or len(values)>20 or min(values)<0: raise ValueError('provide 1 to 20 nonnegative values and matching labels')
    image = Image.new('RGB',(800,480),'white')
    draw = ImageDraw.Draw(image)
    width = 720 / len(values)
    for i, value in enumerate(values):
        x = 40 + i*width
        height = 350*value/max(max(values),1)
        draw.rectangle((x,400-height,x+width*0.7,400),fill='#16704d')
        draw.text((x,410),str(labels[i])[:12].encode('ascii','replace').decode(),fill='black')
    path = Path('outputs') / (filename + '.png')
    path.parent.mkdir(exist_ok=True)
    image.save(path)
    return {'path':path.as_posix()}
