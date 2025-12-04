FROM node:18-alpine

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm install

COPY . .

# Expose port
EXPOSE 5173

# Run the dev server
CMD ["npm", "run", "dev", "--", "--host"]
