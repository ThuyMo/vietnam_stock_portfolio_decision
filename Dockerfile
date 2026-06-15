# Use Python 3.11 slim image
FROM python:3.11-slim

# Set working directory
WORKDIR /app

# Install live market data adapter dependency
RUN pip install --no-cache-dir vnstock

# Copy project files
COPY . .

# Set environment variables
ENV PYTHONUNBUFFERED=1 \
    VN_STOCK_UI_PORT=8080 \
    VN_STOCK_PROVIDER=http \
    VN_STOCK_API_BASE_URL=http://127.0.0.1:8898 \
    VN_STOCK_HTTP_TIMEOUT=45 \
    VNSTOCK_ADAPTER_PORT=8898 \
    VNSTOCK_SYMBOLS=FPT,ACB,VCB \
    VNSTOCK_CACHE_SECONDS=300 \
    VN_STOCK_DATA_DIR=/app/mcp/vietnam_stock_mcp/data

# Create data directory if it doesn't exist
RUN mkdir -p /app/mcp/vietnam_stock_mcp/data

# Run the live provider adapter and UI server
ENTRYPOINT ["bash", "scripts/run-agentbase-live.sh"]
