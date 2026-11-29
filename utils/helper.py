from utils.banner import Banner
import random

def helper():
    banner = Banner()
    banners = [banner.banner1, banner.banner2, banner.banner3]
    print(random.choice(banners))

