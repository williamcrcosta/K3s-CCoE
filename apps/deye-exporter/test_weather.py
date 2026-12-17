import unittest
from datetime import date, datetime, timedelta

import weather


class Weather(unittest.TestCase):
    def test_local_boundary_and_missing_data(self):
        day = date(2024, 2, 29)
        hours = [(datetime(2024, 2, 29) + timedelta(hours=h)).isoformat(timespec='minutes')
                 for h in range(25)]
        data = dict(hourly_units=weather.FIELDS, hourly=dict(
            time=hours, temperature_2m=[20]*24+[25], cloud_cover=[50]*25,
            global_tilted_irradiance=[0]+[100]*24, precipitation=[10]+[0]*23+[2]))
        self.assertEqual(list(weather.aggregate(data, day, day, 'archive')),
                         [(day, 2.4, 20, 2, 50, 'archive')])
        data['hourly']['cloud_cover'][3] = None
        self.assertEqual(list(weather.aggregate(data, day, day, 'archive')), [])
