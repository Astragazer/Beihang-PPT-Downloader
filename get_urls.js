// 1. 获取网页中所有的图片元素
let allImages = document.querySelectorAll('img');
let pptUrls =[];

// 2. 遍历图片，利用尺寸特征过滤掉网页上的小图标、头像等，只保留PPT图片
allImages.forEach(img => {
    // PPT缩略图的宽度通常大于150px，你可以根据实际情况调整这两个数值
    if (img.width > 150 && img.height > 80) {
        // 获取图片的真实URL
        let src = img.src || img.getAttribute('data-src'); 
        if (src && !pptUrls.includes(src)) {
            pptUrls.push(src);
        }
    }
});

// 3. 打印结果
console.log(`共找到 ${pptUrls.length} 张PPT图片链接：`);
console.log(pptUrls.join('\n'));

// 4. (可选) 生成一个下载列表文件供后续使用
let blob = new Blob([pptUrls.join('\n')], {type: "text/plain;charset=utf-8"});
let link = document.createElement("a");
link.href = URL.createObjectURL(blob);
link.download = "ppt_urls.txt";
link.click();