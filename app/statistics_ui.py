"""Operational selection statistics, never biomarker scores or rankings."""
class StatisticsWork:
    def _statistics_page(self):
        if self.is_demo:
            from .demo_charts import DemoCharts
            body=self._page('Statistics — demonstration','DEMONSTRATION · FICTIONAL DATA · training only')
            body.grid_columnconfigure(0,weight=1);body.grid_rowconfigure(0,weight=1)
            self.demo_charts=DemoCharts(body,initial='Exclusion reasons summary',on_project=self._show_project_overview)
            self.demo_charts.grid(row=0,column=0,sticky='nsew')
        else:self._project_overview_page(title='Statistics')
