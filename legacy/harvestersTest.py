#a very simple script to test access to Basler cameras on the visible network

import os

# Set ONLY the Basler CTI path
os.environ['GENICAM_GENTL64_PATH'] = r'C:\Program Files\Basler\pylon 7\Runtime\x64'

from harvesters.core import Harvester
import logging
logging.basicConfig(level=logging.DEBUG)

h = Harvester()
h.add_file(r'C:\Program Files\Basler\pylon 7\Runtime\x64\ProducerGEV.cti')
h.update()
print(h.device_info_list)
