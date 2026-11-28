import os
from datetime import datetime, timedelta, timezone

import boto3

INSTANCE_ID = "i-081fd67da67cd365e"
REGION = "ap-southeast-2"


def fetch_cpu_series(hours=1):
    cloudwatch = boto3.client("cloudwatch", region_name=REGION)
    end = datetime.now(timezone.utc)
    start = end - timedelta(hours=hours)

    response = cloudwatch.get_metric_statistics(
        Namespace="AWS/EC2",
        MetricName="CPUUtilization",
        Dimensions=[{"Name": "InstanceId", "Value": INSTANCE_ID}],
        StartTime=start,
        EndTime=end,
        Period=300,
        Statistics=["Average"],
    )

    points = sorted(response["Datapoints"], key=lambda p: p["Timestamp"])

    return [
        {
            "timestamp": p["Timestamp"].isoformat(),
            "cpu_utilization_percent": round(p["Average"], 2),
            "unit": "Percent",
            "source": "AWS CloudWatch",
        }
        for p in points
    ]


if __name__ == "__main__":
    readings = fetch_cpu_series(1)
    print(f"Retrieved {len(readings)} CPU readings")
    for reading in readings:
        print(reading)
